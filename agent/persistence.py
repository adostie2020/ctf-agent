"""Harness-driven brain persistence (Phase 2a).

The bug this fixes: brain recall (``r``) happened but nothing was ever *saved*,
because saving was advisory — the system prompt asked the model to call ``s``/``ss``
and the model didn't. Here the **harness** performs the writes deterministically, so
verified findings, operational blockers, and a run summary land in brain on every run
regardless of model behavior.

Division of labor:
- **Harness owns writes** — ``s`` (verified findings + blockers) and ``ss`` (session
  start + save). Single source of truth.
- **Model owns reads/feedback** — ``r`` (recall) and ``f`` (close loops), plus the
  ``report_blocker`` tool. Not handled here.

Everything is best-effort and guarded like ``main._persist_finding`` — a brain error
emits a note and the run continues; persistence must never kill a run. When brain is
disabled (no session) every method is a no-op.

Self-contained and dependency-light so the wiring in ``main.py`` stays minimal.
"""

import re
import uuid
from urllib.parse import urlparse

# Symptom classes the heuristic recognizes. We only persist operational walls that
# recur across runs (the target rate-limiting, timing out, refusing, WAF-blocking);
# anything unrecognized is treated as model-misuse (bad args) and NOT persisted, so
# the errors namespace stays signal-rich.
_SYMPTOM_PATTERNS = [
    ("connection-timeout", re.compile(r"\b(timed?\s*out|timeout|etimedout|read timeout)\b", re.I)),
    ("connection-refused", re.compile(r"\b(connection refused|econnrefused|failed to connect|connection error|connection reset)\b", re.I)),
    ("http-429-ratelimit", re.compile(r"\b(429|too many requests|rate[\s-]?limit)\b", re.I)),
    ("waf-block", re.compile(r"\b(403|forbidden|blocked|access denied|web application firewall|\bwaf\b|captcha)\b", re.I)),
]

# Number of consecutive same-symptom errors against the target before the heuristic
# persists a blocker. 2 = one blip won't trigger, a genuine wall trips fast.
BLOCKER_STREAK_THRESHOLD = 2


def target_slug(target_url: str) -> str:
    """Stable, recall-friendly slug for a target's host (e.g. 'juice-shop')."""
    parsed = urlparse(target_url if "://" in target_url else f"http://{target_url}")
    host = parsed.hostname or parsed.netloc or target_url
    return _slug(host)


def _slug(text: str) -> str:
    """Lowercase kebab slug: alnum runs joined by '-', trimmed. Never empty."""
    s = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return s or "unknown"


def classify_symptom(content: str) -> str | None:
    """Return a recognized blocker symptom class for failed-tool text, or None.

    Pattern-matches the error text of a tool that actually failed (see
    ``observe_tool_result`` — the heuristic only runs on is_error results). Scanning
    successful output is deliberately avoided: enumeration tools (ffuf/nikto/nmap)
    legitimately list status codes like 403 in their output, which would false-trigger
    a waf-block. In-body 429/WAF on a *successful* request is left to the agent's
    report_blocker tool. Unrecognized text returns None (model-misuse, not a wall).
    """
    if not content:
        return None
    for symptom, pattern in _SYMPTOM_PATTERNS:
        if pattern.search(content):
            return symptom
    return None


class BrainPersistence:
    """Per-run brain writer. One instance per ``run_agent`` invocation.

    Holds the brain MCP session, the SSE ``emit`` callback, the run's identity, and
    the small amount of per-run state the blocker heuristic and the run-summary need
    (consecutive-error streak, dedupe set, accumulated key decisions).
    """

    def __init__(self, brain_session, emit, *, namespace: str, task_id: str,
                 target_url: str, goal: str) -> None:
        self.brain = brain_session  # None when brain is disabled -> all no-ops
        self.emit = emit
        self.namespace = namespace
        self.task_id = task_id
        self.target = target_slug(target_url)
        self.goal = goal
        # Blocker heuristic state.
        self._last_symptom: str | None = None
        self._streak = 0
        self._persisted_symptoms: set[str] = set()
        # Accumulated for the run-end ss(save) key_decisions (deterministic).
        self.verified_findings: list[str] = []
        self.persisted_blockers: list[str] = []

    @property
    def enabled(self) -> bool:
        return self.brain is not None

    async def _call(self, tool: str, arguments: dict, narration: str) -> None:
        """Run one brain write, surfaced to the operator as a real tool call.

        Emits a reasoning narration, then a tool_call/tool_result pair (tagged
        source=harness so the console can distinguish harness writes from model
        calls). Best-effort: any failure becomes an is_error tool_result and the run
        continues.
        """
        if not self.enabled:
            return
        await self.emit({"type": "reasoning", "content": narration})
        call_id = f"harness-{uuid.uuid4().hex[:12]}"
        await self.emit({
            "type": "tool_call", "id": call_id, "name": tool,
            "input": arguments, "source": "harness",
        })
        try:
            result = await self.brain.call_tool(tool, arguments=arguments)
            content = result.content[0].text if result.content else ""
            is_error = False
        except Exception as exc:
            content = f"brain {tool} write failed: {exc}"
            is_error = True
        await self.emit({
            "type": "tool_result", "id": call_id, "content": content,
            "is_error": is_error, "source": "harness",
        })

    async def session_start(self) -> None:
        await self._call(
            "ss",
            {"action": "start", "namespace": self.namespace,
             "session_id": self.task_id, "goals": self.goal},
            "Opening brain session for this run…",
        )

    async def store_finding(self, finding: dict, verification: dict) -> None:
        """Persist a VERIFIED finding as an episodic memory. No-op otherwise."""
        if not self.enabled:
            return
        if (verification or {}).get("status") != "verified":
            return  # only confirmed ground truth gets persisted
        title = finding.get("title") or "finding"
        challenge_key = finding.get("challenge_key") or verification.get("challenge_key")
        category = verification.get("category") or ""
        key = _slug(challenge_key or title)
        episode_id = f"finding:{self.target}:{key}"
        # Lead with bare searchable tokens, then prose (brain recall-head convention).
        head = " ".join(t for t in [self.target, category, challenge_key or "", title] if t)
        detail = (finding.get("detail") or "").strip()
        text = f"{head} — {detail}; verified".strip()
        await self._call(
            "s",
            {"namespace": self.namespace, "target": "episodic",
             "data": {"episode_id": episode_id, "text": text}},
            f"Persisting verified finding '{title}' to brain…",
        )
        self.verified_findings.append(
            f"VERIFIED {title}" + (f" (challenge {challenge_key})" if challenge_key else "")
        )

    async def store_blocker(self, symptom: str, detail: str = "",
                            tool: str | None = None) -> None:
        """Persist an operational blocker to the errors namespace (dedup per run)."""
        if not self.enabled:
            return
        symptom_slug = _slug(symptom)
        if symptom_slug in self._persisted_symptoms:
            return  # already persisted this symptom this run
        self._persisted_symptoms.add(symptom_slug)
        episode_id = f"error:{self.target}:{symptom_slug}"
        head = " ".join(t for t in [self.target, tool or "", symptom] if t)
        text = f"{head} — {detail}".strip(" —")
        await self._call(
            "s",
            {"namespace": "errors", "target": "episodic",
             "data": {"episode_id": episode_id, "text": text}},
            f"Detected blocker '{symptom}' against {self.target} — persisting…",
        )
        self.persisted_blockers.append(f"BLOCKER {symptom} on {self.target}")

    async def observe_tool_result(self, tool_name: str, content: str,
                                  is_error: bool) -> None:
        """Feed one tool result through the blocker heuristic.

        Persists a blocker when the same recognized symptom class recurs on
        BLOCKER_STREAK_THRESHOLD consecutive *failed* tool calls. A successful call,
        or a failure with no recognized symptom, resets the streak (it broke the
        consecutive run). Only failures are classified — a target rate-limiting,
        timing out, or refusing connections surfaces as a raised tool error; scanning
        successful output would false-trigger on enumerated status codes.
        """
        if not self.enabled:
            return
        symptom = classify_symptom(content) if is_error else None
        if symptom is None:
            self._last_symptom = None
            self._streak = 0
            return
        if symptom == self._last_symptom:
            self._streak += 1
        else:
            self._last_symptom = symptom
            self._streak = 1
        if self._streak >= BLOCKER_STREAK_THRESHOLD:
            await self.store_blocker(
                symptom,
                detail=f"recurred on {self._streak} consecutive {tool_name} calls",
                tool=tool_name,
            )

    async def session_save(self, summary: str) -> None:
        """Close the brain session with a deterministic key_decisions index."""
        key_decisions = self.verified_findings + self.persisted_blockers
        await self._call(
            "ss",
            {"action": "save", "namespace": self.namespace,
             "session_id": self.task_id, "summary": summary or "",
             "key_decisions": key_decisions},
            "Persisting run summary to brain…",
        )
