# Backlog — open, non-Phase-2 work

Open TODOs that are **not** part of the Phase 2 brain-backed iterative loop (see `HANDOFF.md`). Each
item points to its full write-up in `CHANGELOG.md` (the archived `HANDOFF.md` "Remaining work"
section). Items already shipped — file logging (commit `ee7cd07`), serve-findings + run-summary
(commit `3c43188`), result-on-success, and the 429 backoff (now Phase 1 on `phase1-itpm-ratelimit-fix`)
— are intentionally **not** listed here.

## UI "running forever" (diagnosis only; reproduce, then fix)
- **Bug A — EventSource reconnects to a dead queue.** On stream close the browser auto-reconnects; a
  new `event_generator` finds a non-`None` but empty queue and `await queue.get()` hangs forever, so
  status stays "Running". Cleanest fix: fast-path guard at the top of `event_generator` that, if the
  task is already `done`/`error`, emits a terminal `done` and returns. `agent/main.py`
  `event_generator` + `web/src/lib/task-context.tsx`.
- **Bug B — `onerror`/`done` race flashes "Error".** EventSource fires `onerror` on normal close; if it
  lands before the `done` payload, status flips to "error" then corrects to "idle". Track a
  `doneReceivedRef` so `onerror` skips its error branch after `done`. `web/src/lib/task-context.tsx`.

See `CHANGELOG.md` → Remaining work → item 4 (Bug A / Bug B).

## Unresolved code-review findings (from the 2026-06-02 review)
- **Fix #1 (medium) — misleading mock-data fallback during a live run.** `console/page.tsx` and
  `findings/page.tsx` fall back to `mockFindings` (incl. a fake flag) when a running task hasn't
  produced findings yet, with no "sample data" label on the console. Gate the fallback on run state
  (only when no run has started) and show an empty state once a run is active.
- **Fix #2 (medium) — fragile verifier selection.** `agent/verification.py` `select_verifier()` picks
  `JuiceShopChallengeVerifier` only when `"juice" in host`; a Juice Shop reached by IP/alias silently
  falls back to flag-only and every exploit reports `unverifiable`. Probe `{base}/api/Challenges` (or
  always attempt the challenge verifier and self-degrade); a composite verifier is cleanest.
- **Fix #3 (low) — `in`-operator prototype-chain pitfall.** `web/src/components/operator/tool-call-item.tsx`
  uses `tool.name in BRAIN_TOOLS`, matching inherited keys (`constructor`, `toString`, …). Use
  `Object.prototype.hasOwnProperty.call(...)` or back it with a `Map`.

See `CHANGELOG.md` → Remaining work → item 4 (Fix #1/#2/#3).

## Agent hardening
- **`target_url` guard + echo resolved target.** Reject/normalize a `target_url` that resolves to the
  harness itself (tools `:9876`, agent `:8000`, bare `localhost`/`127.0.0.1`) in `create_task`, and
  emit the resolved target as the first stream event so the operator sees what's actually attacked.
  `agent/main.py`. (The paired "set `result` on success" half is already done.)
  See `CHANGELOG.md` → Remaining work → item 4b.

## Frontend resilience
- **Hard-reload recovery.** Persist `taskId` (e.g. `sessionStorage`) and rehydrate findings + status on
  mount so an F5 restores the run. The durable read endpoint (`GET /tasks/{id}/findings`) already
  exists; only client-side id persistence is missing.
- **SSE event replay/buffer per task (optional, bigger).** Buffer events server-side so a reconnecting
  console replays — fixes the root single-consumer-queue design (also the substrate of Bug A above).
  See `CHANGELOG.md` → Remaining work → item 4c (still-open) and item 4 (Bug A).

## Optional / later
- **Stream Claude tokens.** Switch `run_agent` to `client.messages.stream` so first reasoning text
  appears in ~1s instead of a ~9s burst. `CHANGELOG.md` → Remaining work → item 0b.
- **Auth-gate the operator console.** Next.js middleware (`web/src/middleware.ts`) on
  `/console|/agent|/activity|/findings`, gated on an `OPERATOR_TOKEN`. `CHANGELOG.md` → item 6.
- **Build the target attack surface.** `web/src/app/(target)/` is a "Coming soon" stub; the real CTF
  needs a vulnerable login + flag-gated route. `CHANGELOG.md` → item 7.
