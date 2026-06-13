# Handoff — CTF Red-Team Agent

> Clean, forward-looking handoff. **Full project history is in `CHANGELOG.md`** (the entire prior
> handoff was archived there). **Open non-Phase-2 TODOs are in `BACKLOG.md`.** Architecture is in
> `CLAUDE.md`. This file = current state + the **Phase 2** plan.

## Goal

An LLM agent (Claude + security tools over MCP + `brain` persistent memory) autonomously finds and
exploits vulnerabilities in organizer-owned, deliberately vulnerable targets (Juice Shop, DVWA),
observed live in the operator console. Next milestone: **Phase 2 — a brain-backed iterative loop so
the agent persists and reuses knowledge across runs.**

## Current state

- **Phase 1 (ITPM rate-limit fix) landed on branch `phase1-itpm-ratelimit-fix`:**
  - `agent/compression.py` (new) — `ingest_tool_output()` caps a single MCP tool result at
    `TOOL_OUTPUT_CAP=6144` chars; over-cap blobs are persisted to `results/<task_id>/tool-<id>.txt`
    and replaced in the transcript by a `claude-haiku-4-5` summary + on-disk pointer (hard-truncation
    fallback if the Haiku call fails). This is the load-bearing ITPM fix — big scan blobs are no longer
    re-sent verbatim every turn.
  - `agent/main.py` — `_create_with_backoff()` (retry-after-aware 429 pausing so a transient spike
    pauses, not kills, a run) + client `max_retries=5`; prompt caching via `_system_blocks()` (cost
    lever, not the ITPM fix).
  - **Verified:** `py_compile` clean; code-reviewed (correctness clean). **Live end-to-end run not yet
    confirmed** — run it and record the result here.
- **Stack:** 5 services (`tools`, `agent`, `web`, `juice-shop`, `dvwa`). **Brain is ENABLED**
  (`.env` `BRAIN_TOKEN` set). Run `docker compose up -d --build`; tail `docker compose logs -f agent`;
  browse **`http://127.0.0.1:3000/agent`** (IPv4 — not `localhost`; see `CHANGELOG.md` env notes for
  the WSL/IPv6 and `node_modules` quirks).

## What didn't work — the problem Phase 2 must fix

Brain is enabled, but **recent runs make recall (`r`) calls yet do NOT make save calls (`s`/`ss`/`f`),
so nothing persists across runs.** Root cause (confirmed in `agent/main.py`): brain saving is
**advisory only** — the system prompt (~lines 262–275) *asks* the model to save, and **nothing in the
harness ever calls the save tools itself.** The model simply doesn't, so cross-run memory is dead.

The fix is the long-stated principle: **brain must do real structural work, not stay advisory.**

## Next steps — Phase 2: brain-backed iterative loop + structural persistence

**Two problems compound:** (1) even with Phase 1 capping per-turn input, `run_agent` is still one flat
growing transcript (`MAX_TURNS=15`); (2) memory isn't persisted because saving is advisory.

### Architecture (two nested loops)
- **Outer loop = iterations.** Each iteration pursues one bounded sub-goal (e.g. "enumerate
  endpoints", "test auth on /rest/user") with its own *fresh, small* working transcript.
- **Inner loop = turns within an iteration** — the same Claude↔tool cycle as today, capped low (~4–6).
- **Brain is the spine between iterations — and the HARNESS drives the writes, not the model** (this is
  the core fix for the no-saves problem). At each iteration boundary the harness itself:
  1. calls `claude-haiku-4-5` (already wired in `compression.py`) to **distill the iteration's
     outcome** — confirmed facts, endpoints, candidate vulns, what failed;
  2. **calls brain `s` (store) and `f` (close recalled loops) directly** via
     `brain_session.call_tool("s"/"f", arguments=…)`.
  At run end the harness calls `ss(action="save", key_decisions=[…])` directly too. Persistence now
  happens regardless of model behavior.
- **Recall (`r`) at iteration start**, scoped to the sub-goal.
- **Key property:** per-request token count is bounded by ONE iteration's working set, not the whole
  run — this holds ITPM flat alongside Phase 1.
- **Preserve the SSE contract** (`reasoning`/`tool_call`/`tool_result`/`finding`/`done`). Iteration
  boundaries + harness-driven brain writes surface as `reasoning` events + real `tool_call`/
  `tool_result` events, so the operator can *see* the saves happening (visible proof the fix works).

### Implementation targets (`agent/main.py`, reuse `agent/compression.py`)
1. Restructure `run_agent`'s flat `for _turn in range(MAX_TURNS)` into outer-iteration + inner-turn
   loops.
2. **Sub-goal planner** — a short `claude-haiku-4-5` call reading brain `r` recall + the prior
   iteration's outcome to pick the next sub-goal. *(Mechanics to finalize — see open questions.)*
3. **Iteration-end brain writes (the core fix)** — add an iteration-distill helper alongside
   `ingest_tool_output` in `compression.py`, then have the harness call `s`/`f`. Brain tools are
   already routed via `tool_owner`/`call_tool` (`agent/main.py` ~`:443–467`, `:567–569`), so the
   harness can call them directly.
4. **Iteration reset without dropping live state** — flush in-flight finding/exploit state to brain or
   carry it forward when the working transcript resets.
5. **Inner-turn cap + termination** — when an iteration ends, when the whole run is "done".
6. **Run-end `ss(...)`** called by the harness.

**Models:** main loop stays `claude-sonnet-4-6`; sub-goal planning + iteration distillation use
`claude-haiku-4-5`. Brain stays **enabled**.

### Open design questions — confirm with the user before/while building
- Sub-goal planner: a Claude planning step vs. a heuristic.
- Exact `s` episode shape (`episode_id`, `text`), what `r` queries per iteration, when to `f`.
- Reset-without-state-loss mechanics.
- Inner-turn cap + whole-run termination conditions.

### Verification (live, brain on)
Run a broad goal against `http://juice-shop:3000`; tail `docker compose logs -f agent`. Confirm:
- (a) iteration-boundary `reasoning` events;
- (b) **actual `s`/`f`/`ss` brain `tool_call`/`tool_result` events in the stream + `events.jsonl`** —
  the direct fix for the no-saves problem;
- (c) per-request input bounded by one iteration's working set;
- (d) a **second** run's `r` recall surfaces the first run's stored episodes verbatim (cross-run
  memory restored);
- (e) SSE contract unchanged; console still streams.

## Key files
- `agent/main.py` — `run_agent` loop (Phase 2 target); brain wiring `tool_owner`/`call_tool`
  (~`:443–467`, `:567–569`); brain system-prompt guidance (~`:262–275`).
- `agent/compression.py` — Phase 1 cap+compress; reuse its `claude-haiku-4-5` distill pattern for
  iteration-end brain writes.
- `CHANGELOG.md` — full history (all prior banners + reference body). `BACKLOG.md` — open non-Phase-2
  work. `CLAUDE.md` — architecture + commands.
