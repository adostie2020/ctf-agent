import asyncio
import json
import os
import time
import uuid
from contextlib import AsyncExitStack

import anthropic
import httpx
import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from mcp import ClientSession
from mcp.client.sse import sse_client
from mcp.client.streamable_http import streamablehttp_client
from pydantic import BaseModel

app = FastAPI(title="CTF Red-Team Agent")

# Security tools MCP server (nmap, sqlmap, ffuf, nikto, http_request).
TOOLS_MCP_URL = os.environ.get("TOOLS_MCP_URL", "http://tools:9876/sse")

# Brain persistent-memory MCP server (optional — enabled when Keycloak creds are set).
BRAIN_URL = os.environ.get("BRAIN_URL", "https://brain.amnesia-labs.com/mcp")
BRAIN_NAMESPACE = os.environ.get("BRAIN_NAMESPACE", "ctf-agent")

MAX_TURNS = 15

# In-memory task store: task_id -> {status, result, queue}
tasks: dict[str, dict] = {}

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
    tasks[task_id] = {"status": "pending", "result": None, "queue": None}
    asyncio.create_task(run_agent(task_id, req.target_url, req.goal))
    return {"task_id": task_id}


@app.get("/tasks/{task_id}", response_model=TaskStatus)
async def get_task(task_id: str) -> TaskStatus:
    if task_id not in tasks:
        raise HTTPException(status_code=404, detail="Task not found")
    t = tasks[task_id]
    return TaskStatus(task_id=task_id, status=t["status"], result=t["result"])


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
            item = await queue.get()
            if item is None:
                status = tasks[task_id]["status"]
                result = tasks[task_id].get("result")
                done_event = json.dumps(
                    {"type": "done", "status": status, "result": result}
                )
                yield f"data: {done_event}\n\n"
                break
            yield item

    return StreamingResponse(event_generator(), media_type="text/event-stream")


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
        "vulnerabilities and capture flags."
    )
    if not brain_enabled:
        return base
    return base + (
        "\n\nYou also have a persistent-memory 'brain' (tools r, s, ss, f, and "
        f"others) scoped to namespace '{BRAIN_NAMESPACE}'. Use it to carry "
        "knowledge across tasks:\n"
        "- BEFORE scanning, call r(query=...) to recall what you already know "
        "about this target, its endpoints, and past findings — don't re-discover "
        "what brain already holds.\n"
        "- When you confirm a vulnerability or capture a flag, call "
        "s(target=\"episodic\", data={episode_id, text}) to store it.\n"
        "- After a recalled approach works or fails, close the loop with "
        "f(episode_id, outcome).\n"
        "- At the end of the task, call ss(action=\"save\", key_decisions=[...]) "
        "to record what you learned."
    )


def _root_causes(exc: BaseException) -> list[BaseException]:
    """Flatten an (anyio) ExceptionGroup down to its leaf exceptions.

    The MCP client connections run inside anyio task groups, so any error
    raised in the agentic loop (e.g. an Anthropic API error) reaches our
    handler wrapped — often doubly-nested — in an ExceptionGroup whose str()
    is just "unhandled errors in a TaskGroup". This recovers the real causes.
    """
    subs = getattr(exc, "exceptions", None)
    if subs:
        leaves: list[BaseException] = []
        for sub in subs:
            leaves.extend(_root_causes(sub))
        return leaves
    return [exc]


async def run_agent(task_id: str, target_url: str, goal: str) -> None:
    queue: asyncio.Queue = asyncio.Queue()
    tasks[task_id]["queue"] = queue
    tasks[task_id]["status"] = "running"

    async def emit_system(text: str) -> None:
        await queue.put(f"data: {json.dumps({'type': 'reasoning', 'content': text})}\n\n")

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
                    await emit_system(f"Brain unavailable, continuing tools-only: {brain_exc}")

            anthropic_tools = [
                {
                    "name": tool.name,
                    "description": tool.description or "",
                    "input_schema": tool.inputSchema,
                }
                for tool in all_tools
            ]

            client = anthropic.AsyncAnthropic()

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

            for _turn in range(MAX_TURNS):
                try:
                    response = await client.messages.create(
                        model="claude-sonnet-4-6",
                        max_tokens=4096,
                        system=_build_system_prompt(brain_enabled),
                        messages=messages,
                        tools=anthropic_tools,
                    )
                except anthropic.APIError as api_exc:
                    # Surface the real Claude API error (e.g. credit balance,
                    # rate limit) before it propagates into the MCP task groups
                    # and gets wrapped as an opaque "TaskGroup" ExceptionGroup.
                    await emit_system(f"Claude API error: {api_exc}")
                    tasks[task_id]["status"] = "error"
                    tasks[task_id]["result"] = str(api_exc)
                    break

                tool_use_blocks = []
                for block in response.content:
                    if block.type == "text":
                        event = json.dumps({"type": "reasoning", "content": block.text})
                        await queue.put(f"data: {event}\n\n")
                    elif block.type == "tool_use":
                        tool_use_blocks.append(block)
                        event = json.dumps(
                            {
                                "type": "tool_call",
                                "id": block.id,
                                "name": block.name,
                                "input": block.input,
                            }
                        )
                        await queue.put(f"data: {event}\n\n")

                # Append the full assistant message (preserves all content blocks)
                messages.append({"role": "assistant", "content": response.content})

                if response.stop_reason == "end_turn":
                    break

                # Execute tool calls and collect results
                tool_results = []
                for block in tool_use_blocks:
                    session = tool_owner.get(block.name, tools_session)
                    is_error = False
                    try:
                        mcp_result = await session.call_tool(block.name, arguments=block.input)
                        result_content = (
                            mcp_result.content[0].text
                            if mcp_result.content
                            else ""
                        )
                    except Exception as tool_exc:
                        result_content = f"Tool error: {tool_exc}"
                        is_error = True

                    # Stream the tool result back to the operator console so the
                    # call and its output are paired by id.
                    result_event = json.dumps(
                        {
                            "type": "tool_result",
                            "id": block.id,
                            "content": result_content,
                            "is_error": is_error,
                        }
                    )
                    await queue.put(f"data: {result_event}\n\n")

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
                tasks[task_id]["status"] = "done"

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

    finally:
        await queue.put(None)


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8000)
