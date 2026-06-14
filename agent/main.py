import asyncio
import json
import logging
import os
import time
import uuid
from contextlib import AsyncExitStack
from datetime import datetime, timezone

import anthropic
import httpx
import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from mcp import ClientSession
from mcp.client.sse import sse_client
from mcp.client.streamable_http import streamablehttp_client
from pydantic import BaseModel

from compression import ingest_tool_output
from persistence import BrainPersistence
from verification import select_verifier

app = FastAPI(title="CTF Red-Team Agent")

# Security tools MCP server (nmap, sqlmap, ffuf, nikto, http_request).
TOOLS_MCP_URL = os.environ.get("TOOLS_MCP_URL", "http://tools:9876/sse")

# Brain persistent-memory MCP server (optional — enabled when Keycloak creds are set).
BRAIN_URL = os.environ.get("BRAIN_URL", "https://brain.amnesia-labs.com/mcp")
BRAIN_NAMESPACE = os.environ.get("BRAIN_NAMESPACE", "ctf-agent")

MAX_TURNS = 15

# Where verified/reported findings are persisted (one JSON line per finding).
RESULTS_DIR = os.environ.get("RESULTS_DIR", "/app/results")

# Where per-run logs are written (logs/<task_id>/run.log + events.jsonl).
LOGS_DIR = os.environ.get("LOGS_DIR", "/app/logs")

# Send the module logger to stdout so `docker compose logs agent` is useful;
# per-run file handlers are attached on top of this in RunLog.
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
log = logging.getLogger("agent")

# In-memory task store: task_id -> {status, result, queue, findings}
tasks: dict[str, dict] = {}

# Built-in agent tools handled inside run_agent (not forwarded to the MCP server).
# They give the agent a uniform channel to report findings and to learn the
# target's catalog of known vulnerabilities so it can label findings correctly.
BUILTIN_TOOLS = [
    {
        "name": "list_known_vulnerabilities",
        "description": (
            "List the known vulnerabilities (challenges) for the current target, each "
            "with a stable `key`. Call this BEFORE report_finding so you can pass the "
            "correct challenge_key. Returns key / name / category / difficulty and "
            "whether each is already solved."
        ),
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "report_finding",
        "description": (
            "Report a vulnerability you have found or exploited. The harness verifies it "
            "against the target's ground truth (for Juice Shop, whether the matching "
            "challenge is now solved) and returns the verdict. Call "
            "list_known_vulnerabilities first to get the right challenge_key."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "title": {"type": "string", "description": "Short title of the vulnerability."},
                "severity": {
                    "type": "string",
                    "enum": ["info", "low", "medium", "high", "critical"],
                },
                "detail": {
                    "type": "string",
                    "description": "How you found/exploited it and the impact.",
                },
                "challenge_key": {
                    "type": "string",
                    "description": (
                        "Juice Shop challenge key from list_known_vulnerabilities, "
                        "when the finding maps to a known challenge."
                    ),
                },
                "captured_flag": {
                    "type": "string",
                    "description": "Flag value captured, if any.",
                },
            },
            "required": ["title", "severity", "detail"],
        },
    },
    {
        "name": "report_blocker",
        "description": (
            "Declare an operational blocker that is wasting your turns — the target "
            "rate-limiting you, timing out, refusing connections, or a WAF blocking "
            "requests. The harness persists it so future runs recall the wall instead "
            "of re-hitting it. Use this for environmental obstacles, NOT for your own "
            "bad tool arguments."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "symptom": {
                    "type": "string",
                    "description": "Short symptom label, e.g. 'rate-limited', 'connection timeout'.",
                },
                "detail": {
                    "type": "string",
                    "description": "What triggered it and any workaround you found.",
                },
            },
            "required": ["symptom"],
        },
    },
]
BUILTIN_TOOL_NAMES = {t["name"] for t in BUILTIN_TOOLS}

# In-memory cache for the brain Bearer token (client_credentials grant).
_brain_token_cache: dict[str, object] = {"access_token": None, "expires_at": 0.0}


class TaskRequest(BaseModel):
    target_url: str
    goal: str


class TaskStatus(BaseModel):
    task_id: str
    status: str  # pending / running / done / error
    result: str | None = None


@app.post("/tasks", status_code=202)
async def create_task(req: TaskRequest) -> dict:
    task_id = str(uuid.uuid4())
    tasks[task_id] = {"status": "pending", "result": None, "queue": None, "findings": []}
    asyncio.create_task(run_agent(task_id, req.target_url, req.goal))
    return {"task_id": task_id}


@app.get("/tasks/{task_id}", response_model=TaskStatus)
async def get_task(task_id: str) -> TaskStatus:
    if task_id not in tasks:
        raise HTTPException(status_code=404, detail="Task not found")
    t = tasks[task_id]
    return TaskStatus(task_id=task_id, status=t["status"], result=t["result"])


@app.get("/tasks/{task_id}/findings")
async def get_findings(task_id: str) -> list[dict]:
    # Durable source of truth: results/<task_id>/findings.jsonl; fall back to in-memory.
    path = os.path.join(RESULTS_DIR, task_id, "findings.jsonl")
    findings: list[dict] = []
    if os.path.exists(path):
        with open(path) as fh:
            for line in fh:
                line = line.strip()
                if line:
                    try:
                        findings.append(json.loads(line))
                    except json.JSONDecodeError:
                        continue
    elif task_id in tasks:
        findings = tasks[task_id]["findings"]
    else:
        raise HTTPException(status_code=404, detail="Task not found")
    return findings


@app.get("/tasks/{task_id}/stream")
async def stream_task(task_id: str) -> StreamingResponse:
    if task_id not in tasks:
        raise HTTPException(status_code=404, detail="Task not found")

    async def event_generator():
        # Wait until the queue is populated by run_agent
        while tasks[task_id]["queue"] is None:
            await asyncio.sleep(0.05)
        queue: asyncio.Queue = tasks[task_id]["queue"]
        while True:
            try:
                item = await asyncio.wait_for(queue.get(), timeout=15.0)
            except asyncio.TimeoutError:
                # Keep-alive ping: prevents proxy/browser idle timeouts during
                # long tool calls (e.g. ffuf takes 120 s with zero SSE output).
                yield ": keep-alive\n\n"
                continue
            if item is None:
                status = tasks[task_id]["status"]
                result = tasks[task_id].get("result")
                done_event = json.dumps(
                    {"type": "done", "status": status, "result": result}
                )
                yield f"data: {done_event}\n\n"
                break
            yield item

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


async def _get_brain_token() -> str | None:
    """Return a Bearer token for the brain MCP server.

    Two modes, in priority order:
    1. A static API token in BRAIN_TOKEN — used directly as the Bearer (this is
       what the Brain portal hands out: base64("brain-<user>:<secret>")).
    2. A Keycloak client_credentials grant via KEYCLOAK_TOKEN_URL/CLIENT_ID/
       CLIENT_SECRET — minted and cached with expiry.

    Returns None when neither is configured, which disables brain and leaves the
    agent running tools-only.
    """
    static_token = os.environ.get("BRAIN_TOKEN")
    if static_token:
        return static_token

    token_url = os.environ.get("KEYCLOAK_TOKEN_URL")
    client_id = os.environ.get("KEYCLOAK_CLIENT_ID")
    client_secret = os.environ.get("KEYCLOAK_CLIENT_SECRET")
    if not (token_url and client_id and client_secret):
        return None

    now = time.time()
    cached = _brain_token_cache["access_token"]
    if cached and now < float(_brain_token_cache["expires_at"]) - 30:
        return str(cached)

    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.post(
                token_url,
                data={
                    "client_id": client_id,
                    "client_secret": client_secret,
                    "grant_type": "client_credentials",
                    "scope": "offline_access",
                },
            )
            resp.raise_for_status()
            payload = resp.json()
    except Exception:
        return None

    access_token = payload.get("access_token")
    if not access_token:
        return None
    expires_in = int(payload.get("expires_in", 300))
    _brain_token_cache["access_token"] = access_token
    _brain_token_cache["expires_at"] = now + expires_in
    return access_token


def _build_system_prompt(brain_enabled: bool) -> str:
    base = (
        "You are a security testing agent equipped with security tools via MCP "
        "(nmap, sqlmap, ffuf, nikto, http_request). You operate only on "
        "organizer-owned, deliberately vulnerable targets in an authorized, "
        "isolated CTF environment. Use the tools systematically to find "
        "vulnerabilities and capture flags.\n\n"
        "When you find or exploit a vulnerability, report it: FIRST call "
        "list_known_vulnerabilities() to see the target's catalog of known "
        "vulnerabilities and find the matching entry, THEN call report_finding(...) "
        "with that challenge_key. The harness verifies each finding against the "
        "target's ground truth and tells you whether it is confirmed — if a finding "
        "comes back UNCONFIRMED, the exploit has not actually succeeded yet, so keep "
        "working until it is VERIFIED."
    )
    if not brain_enabled:
        return base
    return base + (
        "\n\nYou also have a persistent-memory 'brain' scoped to namespace "
        f"'{BRAIN_NAMESPACE}'. The HARNESS automatically saves your verified "
        "findings, any operational blockers, and a run summary — so you do NOT need "
        "to call s(...) or ss(...) yourself. Your job with brain is to READ and give "
        "FEEDBACK:\n"
        "- BEFORE scanning, call r(query=...) to recall what you already know about "
        "this target — its endpoints, past findings, and KNOWN BLOCKERS (also recall "
        "with mode=\"discover\" to catch the global 'errors' namespace) — so you skip "
        "walls and don't re-discover what brain already holds.\n"
        "- After a recalled approach works or fails, close the loop with "
        "f(episode_id, outcome).\n"
        "- If the target rate-limits you, times out, or otherwise blocks you and "
        "you're burning turns on it, call report_blocker(symptom, detail) so the wall "
        "is remembered."
    )


def _system_blocks(brain_enabled: bool) -> list[dict]:
    """Wrap the system prompt in a single cache_control'd text block.

    Render order is tools -> system -> messages, so one breakpoint on the system
    block caches the stable per-run prefix (tools + system) while the growing
    `messages` stay uncached. Cost/latency lever only — cached tokens are still
    transmitted, so this is NOT the ITPM fix (that's output capping + compression).
    """
    return [
        {
            "type": "text",
            "text": _build_system_prompt(brain_enabled),
            "cache_control": {"type": "ephemeral"},
        }
    ]


async def _create_with_backoff(client, emit, *, max_retries: int = 4, **kwargs):
    """Call client.messages.create, pausing on a rate limit instead of failing.

    The SDK client already auto-retries 429/5xx (max_retries on the client). This
    adds an explicit outer layer that honors the server's `retry-after` and emits a
    reasoning event, so a transient ITPM spike pauses — rather than kills — a run.

    RateLimitError subclasses APIError, so it's caught here (before reaching the
    call site's generic `except anthropic.APIError`). After `max_retries` backoffs
    it re-raises, and a genuinely stuck run then surfaces as an API error as before.
    """
    for attempt in range(max_retries + 1):
        try:
            return await client.messages.create(**kwargs)
        except anthropic.RateLimitError as exc:
            if attempt >= max_retries:
                raise
            try:
                retry_after = int(exc.response.headers.get("retry-after", "30"))
            except (AttributeError, ValueError, TypeError):
                retry_after = 30
            delay = min(retry_after, 60)
            await emit(
                {"type": "reasoning", "content": f"Rate limited; backing off {delay}s…"}
            )
            await asyncio.sleep(delay)


def _root_causes(exc: BaseException) -> list[BaseException]:
    """Flatten an (anyio) ExceptionGroup down to its leaf exceptions."""
    subs = getattr(exc, "exceptions", None)
    if subs:
        leaves: list[BaseException] = []
        for sub in subs:
            leaves.extend(_root_causes(sub))
        return leaves
    return [exc]


def _summarize(event: dict) -> str:
    """One-line, truncated summary of an event for the human-readable run log.

    The full, untruncated event is kept in events.jsonl; this is just for the
    timeline view, so tool output and reasoning are clipped to stay readable.
    """
    etype = event.get("type", "?")
    if etype == "reasoning":
        body = (event.get("content") or "").replace("\n", " ")
    elif etype == "tool_call":
        body = f"{event.get('name')} {json.dumps(event.get('input', {}))}"
    elif etype == "tool_result":
        flag = " ERROR" if event.get("is_error") else ""
        body = f"id={event.get('id')}{flag} {(event.get('content') or '').replace(chr(10), ' ')}"
    elif etype == "finding":
        v = event.get("verification") or {}
        body = f"{event.get('severity')} '{event.get('title')}' verdict={v.get('status')}"
    else:
        body = json.dumps(event)
    if len(body) > 500:
        body = body[:500] + "…"
    return body


class RunLog:
    """Per-task logger: a human-readable run.log plus a structured events.jsonl
    under LOGS_DIR/<task_id>/, and propagation to the module logger (stdout).

    Best-effort throughout — logging must never break or slow down a run, so
    every filesystem touch is guarded.
    """

    def __init__(self, task_id: str) -> None:
        self.task_id = task_id
        self.dir = os.path.join(LOGS_DIR, task_id)
        self.logger = logging.getLogger(f"agent.run.{task_id}")
        self.logger.setLevel(logging.INFO)
        self.logger.propagate = True  # also bubble to the root logger -> stdout
        self._handler: logging.Handler | None = None
        try:
            os.makedirs(self.dir, exist_ok=True)
            handler = logging.FileHandler(os.path.join(self.dir, "run.log"))
            handler.setFormatter(
                logging.Formatter("%(asctime)s %(levelname)s %(message)s")
            )
            self.logger.addHandler(handler)
            self._handler = handler
        except Exception:
            pass

    def info(self, msg: str, *args: object) -> None:
        try:
            self.logger.info(msg, *args)
        except Exception:
            pass

    def event(self, event: dict) -> None:
        """Record one streamed event: full JSON to events.jsonl, summary to run.log."""
        try:
            with open(os.path.join(self.dir, "events.jsonl"), "a") as fh:
                fh.write(json.dumps(event) + "\n")
        except Exception:
            pass
        self.info("event[%s] %s", event.get("type", "?"), _summarize(event))

    def close(self) -> None:
        if self._handler is not None:
            try:
                self.logger.removeHandler(self._handler)
                self._handler.close()
            except Exception:
                pass
            self._handler = None


def _persist_finding(task_id: str, finding: dict) -> None:
    """Append a finding to results/<task_id>/findings.jsonl. Best-effort."""
    try:
        task_dir = os.path.join(RESULTS_DIR, task_id)
        os.makedirs(task_dir, exist_ok=True)
        with open(os.path.join(task_dir, "findings.jsonl"), "a") as fh:
            fh.write(json.dumps(finding) + "\n")
    except Exception:
        pass


async def _catalog_text(verifier) -> str:
    fn = getattr(verifier, "catalog_text", None)
    if fn is None:
        return (
            "No known-vulnerability catalog is available for this target; report "
            "findings normally and they will be verified by flag capture."
        )
    return await fn()


async def _handle_report_finding(
    task_id: str, target_url: str, verifier, args: dict, emit, persist
) -> str:
    """Build, verify, emit, and persist a reported finding. Returns the verdict text."""
    finding = {
        "type": "finding",
        "id": str(uuid.uuid4()),
        "ts": datetime.now(timezone.utc).isoformat(),
        "title": args.get("title") or "Untitled finding",
        "severity": args.get("severity") or "info",
        "target": target_url,
        "detail": args.get("detail") or "",
        "challenge_key": args.get("challenge_key"),
        "captured_flag": args.get("captured_flag"),
    }
    result = await verifier.verify(args)
    finding["verification"] = result.to_dict()

    await emit(finding)
    tasks[task_id].setdefault("findings", []).append(finding)
    _persist_finding(task_id, finding)
    # Harness-driven brain write: persist VERIFIED findings to brain (no-op when
    # brain is disabled or the verdict isn't verified). Deterministic — the model
    # is no longer asked to do this.
    await persist.store_finding(finding, finding["verification"])

    v = finding["verification"]
    parts = [f"Finding recorded (id {finding['id']}). Verdict: {v['status'].upper()}."]
    if v.get("challenge_name"):
        parts.append(f"Matched challenge '{v['challenge_name']}' (key {v.get('challenge_key')}).")
    if v.get("note"):
        parts.append(v["note"])
    return " ".join(parts)


async def run_agent(task_id: str, target_url: str, goal: str) -> None:
    queue: asyncio.Queue = asyncio.Queue()
    tasks[task_id]["queue"] = queue
    tasks[task_id]["status"] = "running"

    run_log = RunLog(task_id)
    run_log.info("run start target=%s goal=%s", target_url, goal)

    # Pick a ground-truth verifier for this target (Juice Shop challenge API,
    # otherwise a flag-capture fallback).
    verifier = select_verifier(target_url)

    async def emit(event: dict) -> None:
        """Log a streamed event to the run log and push it to the SSE queue."""
        run_log.event(event)
        await queue.put(f"data: {json.dumps(event)}\n\n")

    async def emit_system(text: str) -> None:
        await emit({"type": "reasoning", "content": text})

    try:
        async with AsyncExitStack() as stack:
            # --- Security tools MCP (SSE) ---
            read, write = await stack.enter_async_context(sse_client(TOOLS_MCP_URL))
            tools_session = await stack.enter_async_context(ClientSession(read, write))
            await tools_session.initialize()

            tool_owner: dict[str, ClientSession] = {}
            tools_response = await tools_session.list_tools()
            for tool in tools_response.tools:
                tool_owner[tool.name] = tools_session
            all_tools = list(tools_response.tools)

            # --- Brain memory MCP (streamable HTTP, optional) ---
            brain_token = await _get_brain_token()
            brain_enabled = False
            brain_session = None
            if brain_token:
                try:
                    b_read, b_write, _ = await stack.enter_async_context(
                        streamablehttp_client(
                            BRAIN_URL,
                            headers={"Authorization": f"Bearer {brain_token}"},
                        )
                    )
                    brain_session = await stack.enter_async_context(
                        ClientSession(b_read, b_write)
                    )
                    await brain_session.initialize()
                    brain_response = await brain_session.list_tools()
                    for tool in brain_response.tools:
                        tool_owner[tool.name] = brain_session
                    all_tools += list(brain_response.tools)
                    brain_enabled = True
                except Exception as brain_exc:
                    brain_session = None
                    await emit_system(f"Brain unavailable, continuing tools-only: {brain_exc}")

            # Harness-driven brain writer. Performs the s/ss persistence the model is
            # no longer asked to do; no-ops entirely when brain_session is None.
            persist = BrainPersistence(
                brain_session, emit,
                namespace=BRAIN_NAMESPACE, task_id=task_id,
                target_url=target_url, goal=goal,
            )
            await persist.session_start()

            anthropic_tools = [
                {
                    "name": tool.name,
                    "description": tool.description or "",
                    "input_schema": tool.inputSchema,
                }
                for tool in all_tools
            ]
            # Built-in findings tools handled locally (not via any MCP session).
            anthropic_tools += BUILTIN_TOOLS

            # Raised retry budget: the SDK auto-retries 429/5xx with exponential
            # backoff; _create_with_backoff adds an explicit retry-after-aware layer.
            client = anthropic.AsyncAnthropic(max_retries=5)

            messages: list[dict] = [
                {
                    "role": "user",
                    "content": (
                        f"Target URL: {target_url}\n"
                        f"Goal: {goal}\n\n"
                        "Use the available security tools to investigate the "
                        "target and accomplish the goal."
                        + (
                            f"\n\nBrain namespace for this run: {BRAIN_NAMESPACE}. "
                            "Recall relevant prior knowledge before you start."
                            if brain_enabled
                            else ""
                        )
                    ),
                }
            ]

            last_assistant_text = ""
            ended_cleanly = False
            for _turn in range(MAX_TURNS):
                try:
                    response = await _create_with_backoff(
                        client,
                        emit,
                        model="claude-sonnet-4-6",
                        max_tokens=4096,
                        system=_system_blocks(brain_enabled),
                        messages=messages,
                        tools=anthropic_tools,
                    )
                except anthropic.APIError as api_exc:
                    # Surface the real Claude API error (e.g. credit balance,
                    # rate limit) before it propagates into the MCP task groups
                    # and gets wrapped as an opaque "TaskGroup" ExceptionGroup.
                    run_log.info("claude api error on turn %d: %s", _turn, api_exc)
                    await emit_system(f"Claude API error: {api_exc}")
                    tasks[task_id]["status"] = "error"
                    tasks[task_id]["result"] = str(api_exc)
                    break

                tool_use_blocks = []
                for block in response.content:
                    if block.type == "text":
                        if block.text:
                            last_assistant_text = block.text
                        await emit({"type": "reasoning", "content": block.text})
                    elif block.type == "tool_use":
                        tool_use_blocks.append(block)
                        await emit(
                            {
                                "type": "tool_call",
                                "id": block.id,
                                "name": block.name,
                                "input": block.input,
                            }
                        )

                # Append the full assistant message (preserves all content blocks)
                messages.append({"role": "assistant", "content": response.content})

                if response.stop_reason == "end_turn":
                    ended_cleanly = True
                    break

                # Execute tool calls and collect results
                tool_results = []
                for block in tool_use_blocks:
                    is_error = False
                    if block.name in BUILTIN_TOOL_NAMES:
                        # Findings tools are handled in-process: report_finding
                        # verifies + emits a finding event; list_known_vulnerabilities
                        # returns the target's catalog.
                        try:
                            if block.name == "report_finding":
                                result_content = await _handle_report_finding(
                                    task_id, target_url, verifier, block.input, emit, persist
                                )
                            elif block.name == "report_blocker":
                                # Agent-declared blocker — the catch-all the narrow
                                # heuristic can miss. Harness persists to errors ns.
                                await persist.store_blocker(
                                    block.input.get("symptom") or "blocker",
                                    block.input.get("detail") or "",
                                )
                                result_content = (
                                    "Blocker recorded; future runs will recall it."
                                )
                            else:  # list_known_vulnerabilities
                                result_content = await _catalog_text(verifier)
                        except Exception as tool_exc:
                            result_content = f"Tool error: {tool_exc}"
                            is_error = True
                    else:
                        session = tool_owner.get(block.name, tools_session)
                        try:
                            mcp_result = await session.call_tool(block.name, arguments=block.input)
                            result_content = (
                                mcp_result.content[0].text
                                if mcp_result.content
                                else ""
                            )
                            # Cap + compress over-cap blobs so a big scan result
                            # isn't re-sent verbatim on every later turn (the ITPM
                            # fix). The compressed string is what holds the
                            # transcript flat AND what the console shows; the full
                            # blob lives in results/<task_id>/ + events.jsonl.
                            result_content = await ingest_tool_output(
                                client,
                                task_id,
                                block.id,
                                block.name,
                                result_content,
                                results_dir=RESULTS_DIR,
                            )
                        except Exception as tool_exc:
                            result_content = f"Tool error: {tool_exc}"
                            is_error = True

                    # Stream the tool result back to the operator console so the
                    # call and its output are paired by id.
                    await emit(
                        {
                            "type": "tool_result",
                            "id": block.id,
                            "content": result_content,
                            "is_error": is_error,
                        }
                    )

                    # Feed real target tool results through the blocker heuristic
                    # (built-in findings tools are in-process, not target calls, so
                    # they stay transparent to the consecutive-error streak).
                    if block.name not in BUILTIN_TOOL_NAMES:
                        await persist.observe_tool_result(
                            block.name, result_content, is_error
                        )

                    tool_results.append(
                        {
                            "type": "tool_result",
                            "tool_use_id": block.id,
                            "content": result_content,
                        }
                    )

                if tool_results:
                    messages.append({"role": "user", "content": tool_results})

            # Mark complete inside the AsyncExitStack block, before the MCP
            # connections are torn down. Closing the tools SSE client can raise
            # an anyio "unhandled errors in a TaskGroup" during teardown; doing
            # this here means that teardown noise can't flip a finished run.
            # Don't overwrite a terminal state already set in the loop (e.g. an
            # API error that broke out early).
            if tasks[task_id]["status"] == "running":
                summary = last_assistant_text or "Run completed."
                if not ended_cleanly:
                    try:
                        prompt = (
                            "You've reached the step limit. Summarize what you accomplished, "
                            "what you found, and what remains — concise, for the operator."
                        )
                        # The turn-cap is only ever reached after a tool-use turn, so
                        # messages already ends with a user(tool_results) message.
                        # The Anthropic API requires alternating roles, so append the
                        # prompt to that trailing user turn rather than adding a second
                        # consecutive user message (which would 400).
                        if messages and messages[-1]["role"] == "user":
                            content = messages[-1]["content"]
                            if isinstance(content, list):
                                content.append({"type": "text", "text": prompt})
                            else:
                                messages[-1]["content"] = [
                                    {"type": "text", "text": str(content)},
                                    {"type": "text", "text": prompt},
                                ]
                        else:
                            messages.append({"role": "user", "content": prompt})
                        resp = await _create_with_backoff(
                            client,
                            emit,
                            model="claude-sonnet-4-6",
                            max_tokens=1024,
                            system=_system_blocks(brain_enabled),
                            messages=messages,
                        )
                        text = "".join(
                            b.text for b in resp.content if b.type == "text"
                        ).strip()
                        if text:
                            summary = text
                    except anthropic.APIError:
                        pass  # keep last_assistant_text fallback
                tasks[task_id]["status"] = "done"
                tasks[task_id]["result"] = summary
                # Run-end brain write, inside the stack so brain_session is still
                # live. Deterministic key_decisions from the verified findings +
                # blockers persisted during the run. No-op when brain is disabled.
                await persist.session_save(summary)

    except Exception as exc:
        # Only record an error if the run didn't already reach a terminal state.
        # This covers two cases: (1) a teardown-race exception after a completed
        # run must not flip it to error; (2) an in-loop error we already reported
        # cleanly must not be clobbered by the opaque TaskGroup wrapper. When this
        # IS the first failure, unwrap the ExceptionGroup so the operator console
        # shows the real cause instead of "unhandled errors in a TaskGroup".
        if tasks[task_id]["status"] == "running":
            leaves = _root_causes(exc)
            message = "; ".join(f"{type(e).__name__}: {e}" for e in leaves) or str(exc)
            tasks[task_id]["status"] = "error"
            tasks[task_id]["result"] = message
        run_log.info("run exception: %s", exc)

    finally:
        run_log.info(
            "run end status=%s findings=%d result=%s",
            tasks[task_id]["status"],
            len(tasks[task_id].get("findings", [])),
            (tasks[task_id].get("result") or "")[:500],
        )
        run_log.close()
        await queue.put(None)


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8000)
