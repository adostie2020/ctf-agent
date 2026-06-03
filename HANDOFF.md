# Handoff: CTF Red-Team Agent Platform

> **2026-06-02 (latest session): the findings-verification mechanic is BUILT but NOT yet run
> end-to-end, and a code review surfaced 3 issues to fix first.** The agent now reports findings via
> a built-in `report_finding` tool and the harness verifies each against the target's ground truth
> (for Juice Shop, the `/api/Challenges` `solved` flag). See **Completed milestones → step 6** for
> what was built, and **Remaining work → step 4** for the 3 review findings the NEXT agent should fix.
> Design plan: `/home/adost/.claude/plans/analyze-the-documentation-make-sunny-raccoon.md`.
> Branch: `master` (worktree `.claude/worktrees/curried-leaping-popcorn`). Changes are uncommitted.

> **2026-06-01 session: the web dev server is now reachable and stable in the browser.**
> Two issues were fixed — see "Completed milestones → step 5". TL;DR:
> 1. **The operator UI is at `/agent`, NOT `/`.** `localhost:3000/` is the deliberately-unlinked CTF
>    target stub. The control panel + live agent stream live at `/agent` (also `/console`,
>    `/activity`, `/findings`).
> 2. **Browse via `http://127.0.0.1:3000/agent`, not `localhost:3000`.** On this Windows+WSL2+Docker
>    Desktop box, `localhost` resolves to IPv6 `::1`, whose forwarding to the container black-holes
>    (page "loads forever"); IPv4 `127.0.0.1` works. Restart Docker Desktop to fix `localhost`.
> 3. The Turbopack crash-loop / endless page reloads were fixed by giving the `web` service its own
>    `node_modules` (anonymous volume) — see below.

## Goal

Build an authorized, isolated vulnerability research platform where an LLM agent (Claude) drives a custom security tools MCP server to autonomously discover and exploit vulnerabilities in deliberately vulnerable target services. The platform consists of:

1. A **FastAPI agent harness** (`agent/`) that runs a Claude agentic loop against MCP security tools
2. A **Next.js operator console** (`web/`) for controlling and observing the agent
3. A **custom MCP tools container** (`tools/`) exposing nmap, sqlmap, ffuf, nikto, and http_request via MCP SSE
4. A top-level **docker-compose** stack tying everything together

---

## Monorepo layout

```
agent/              FastAPI harness — all agent logic (main.py)
tools/              Python MCP SSE server + CLI security tools (server.py)
web/                Next.js 16 operator console + CTF target surface
docker-compose.yml  Five-service stack: tools, agent, web, juice-shop, dvwa
amnesia-labs-plugins/  brain Claude Code plugin (unchanged)
logs/               Runtime log output (empty; wire up when needed)
results/            Scan artifacts (empty; wire up when needed)
```

---

## What's built and working

**`tools/server.py`** — Python MCP SSE server:
- Five tools: `http_request` (httpx async), `ffuf` (JSON output → summary), `nmap`, `sqlmap` (--batch), `nikto`
- 8 KB output cap, 120–180 s timeouts on all CLI tools
- Serves MCP SSE on port 9876 via Starlette + uvicorn

**`agent/main.py`** — FastAPI harness:
- `POST /tasks` — start a task, returns `task_id` (HTTP 202)
- `GET /tasks/{id}` — poll status (`pending|running|done|error`)
- `GET /tasks/{id}/stream` — SSE stream of `{"type":"reasoning"|"tool_call"|"tool_result"|"done"}`
  events. `tool_call` carries an `id`; `tool_result` (added 2026-06-01) carries the same `id` plus
  `content` + `is_error`, so the console pairs each call with its output. `done` carries
  `status` (`done|error`) + `result`.
- `run_agent` — connects to tools MCP SSE **and (optionally) the brain memory MCP**, merges
  both tool lists, runs up to `MAX_TURNS` (15) Claude (`claude-sonnet-4-6`) turns, streams events,
  routes each tool call to its owning MCP session
- In-memory task store only (no persistence across restarts)

**Brain persistent-memory integration (`agent/main.py`)** — wired 2026-05-31, **verified end-to-end 2026-06-01**:
- Second MCP connection to the brain server (`BRAIN_URL`, default
  `https://brain.amnesia-labs.com/mcp`) via `streamablehttp_client` (streamable HTTP, not SSE).
- **Auth: static Bearer token (`BRAIN_TOKEN`), with Keycloak client_credentials as a fallback.**
  `_get_brain_token()` returns `$BRAIN_TOKEN` directly if set; otherwise it POSTs to
  `KEYCLOAK_TOKEN_URL` with `KEYCLOAK_CLIENT_ID`/`KEYCLOAK_CLIENT_SECRET` (client_credentials grant,
  cached in-memory with expiry). The resolved token is passed as `Authorization: Bearer` on the brain
  MCP connection.
  - **Why the change:** the Brain portal does **not** hand out Keycloak service-account creds — it
    issues a ready-made static Bearer token (`base64("brain-<user>:<secret>")`) in its MCP config
    snippet. The original Keycloak-only path could never have worked with what the portal gives out.
    `BRAIN_TOKEN` takes priority; the Keycloak path is kept for self-hosted setups that have it.
- **Graceful degradation**: if neither `BRAIN_TOKEN` nor the `KEYCLOAK_*` trio is set, or token mint /
  brain connect fails, the agent runs exactly as before (tools-only). Brain only lights up when
  configured. (A bad/expired token raises on connect and is caught → "Brain unavailable…" reasoning
  event → continues tools-only. Verified.)
- Both sessions managed via `AsyncExitStack`; a `tool_owner` dict maps each tool name to its session
  so calls route correctly. No name collisions (brain tools `r/s/ss/p/f/a/rr` vs `http_request` etc).
- System prompt gains brain guidance only when enabled: recall (`r`) before scanning, store findings
  (`s`), close the loop (`f`), save decisions at the end (`ss`). Namespace = `BRAIN_NAMESPACE`
  (default `ctf-agent`).
- `mcp` requirement bumped `>=1.0.0` → `>=1.9.0` (`streamablehttp_client` predates 1.0's pin).
  **Installed image has mcp 1.27.2; `streamablehttp_client` imports fine.**
- Env vars added to `docker-compose.yml` agent service and `.env.example`: `BRAIN_TOKEN` (easy path)
  plus the existing `KEYCLOAK_*` (alternative).
- **TESTED END-TO-END (2026-06-01)** — see "Completed milestones → step 3" for the run log.

> Cosmetic cleanup done at the same time: `BURP_MCP_URL` → `TOOLS_MCP_URL`, FastAPI title
> "Burp MCP Agent" → "CTF Red-Team Agent", and the system prompt no longer says "Burp Suite tools".

**`docker-compose.yml`** — five services on `security-net` bridge:

| Service | Host port | Notes |
|---------|-----------|-------|
| `tools` | 9876 | MCP SSE server |
| `agent` | 8000 | FastAPI, requires `ANTHROPIC_API_KEY` |
| `web` | 3000 | Next.js, runs `npm install && npm run dev`. **Has an anonymous `/app/node_modules` volume** (2026-06-01) so the container keeps its own clean Linux install — do NOT remove it. |
| `juice-shop` | 3001 | OWASP Juice Shop — deliberate target |
| `dvwa` | 8081 | DVWA — deliberate target |

**`web/next.config.ts`** — `/api/:path*` rewrites to `${AGENT_URL || "http://localhost:8000"}/:path*`

**`web/src/lib/task-context.tsx`** — `TaskProvider` + `useTask()` React context:
- `startTask(target, goal)` POSTs `/api/tasks`, opens `EventSource` on `/api/tasks/{id}/stream`
- Maps SSE events to `ActivityEvent`: reasoning → reasoning; tool_call → a `ToolCall` (status
  `pending`); **tool_result → merged onto the matching `ToolCall` by `id`** (status `done`/`error`,
  fills `response`); done → idle (or error, surfacing `result`).
- `stopTask()` closes the EventSource client-side (backend has no cancel; this just stops streaming).
- Tracks `status`, `target`, `goal`, `events`, `toolCallCount`, `startedAt`, `error`.

**Operator pages** (`/agent`, `/activity`, `/console`) — wired to live data from `useTask()`.
`/agent` is now the **primary observability workspace** (reworked 2026-06-01): control panel +
live run stats (target, elapsed timer, tool-call/event counts) on the left, an auto-following
**`LiveStream`** (`web/src/components/operator/live-stream.tsx`) on the right with a live/idle
indicator and "jump to latest" affordance. Tool calls render via the rewritten collapsible
`tool-call-item.tsx` (status dot, per-tool color, formatted Request + Result panes).

**`web/src/lib/types.ts`** — `ToolCall` now has `id`, `status` (`pending|done|error`), and a
free-string `name` (the agent also calls brain tools r/s/ss/…, not just the five security tools);
`Finding` type fully defined. New `web/src/components/ui/textarea.tsx` backs the multi-line Goal field.

---

## What worked / decisions made

- **Custom MCP server over Burp Suite** — no Pro license needed; every tool is an explicit MCP action
- **FastAPI + asyncio Queue → SSE** — clean per-task streaming without state leakage
- **Next.js rewrites** — proxies `/api/*` to FastAPI; avoids CORS and works transparently for SSE
- **Python for the agent** — MCP SDK maturity vs. Node.js

## What didn't work / rejected

- **Burp Suite** — requires Pro license for MCP Server BApp; dropped entirely (`burp/` deleted)
- **ZAP** — async job model adds complexity for a turn-by-turn reasoning agent
- **Direct browser → FastAPI** — CORS; rejected in favour of Next.js rewrites

---

## Completed milestones

### ✅ 1. Smoke-test the Docker stack — DONE (2026-05-30)
Full agentic loop verified end-to-end. Agent connects to tools MCP SSE, lists tools, runs Claude turns, calls `http_request` against juice-shop, returns real result, emits `{"type":"done"}`, task → `done`.

**Bug fixed:** `tools/Dockerfile` used `echo '...\n...'` (no `-e`) for the nikto wrapper shebang — shebang and exec landed on one line. Changed to `printf`.

**Known harmless log noise:** `TypeError: 'NoneType' object is not callable` from `/sse` route teardown on SSE client disconnect (Starlette disconnect race on `request._send`). Fires *after* tool result is delivered; does not affect functionality.

**Compose gotcha:** running `docker compose up -d <one-service>` after others were up caused previously-started containers to disappear from `ps`. Always bring needed services up in a single `up -d tools agent juice-shop` invocation.

> The old "Burp Suite tools" cosmetic labels (`BURP_MCP_URL`, "Burp MCP Agent") were renamed on
> 2026-05-31 — see the brain-integration milestone below.

### ✅ 2. Wire the operator console to real data — DONE (2026-05-30)
- `web/src/lib/task-context.tsx` — `TaskProvider`/`useTask()` drives the agent API
- `(operator)/layout.tsx` wraps `<main>` in `<TaskProvider>`
- `agent-control-panel.tsx` — real Target URL + Goal inputs, `startTask()` on submit
- `/agent`, `/activity`, `/console` pages — read live data from `useTask()`

Still on mock data (intentionally):
- `/findings` page uses `mockFindings` — blocked on the findings mechanic (step 4)
- Console findings count hardcoded `0`

### ✅ 3. Wire in brain persistent memory — DONE & VERIFIED END-TO-END (2026-06-01)
The agent opens a second MCP connection to the brain server (streamable HTTP) with a Bearer token,
merges brain's tools (`r/s/ss/p/f/a/rr`) with the security tools, and routes calls per session.
Disabled and harmless when no brain creds are set (tools-only).

**Verified on 2026-06-01 (Docker now reachable from WSL):**
- mcp 1.27.2 in the image; `streamablehttp_client` + `sse_client` import OK.
- `_get_brain_token()` returns `None` with no creds → brain stays disabled, tools-only task runs
  clean (real `http_request` vs juice-shop → `done`, no crash, no spurious "Brain unavailable").
- With `BRAIN_TOKEN` set: **Task 1** called `r` (recall) first → `http_request` → `s` (store a
  finding with a unique marker) → `done`. **Task 2** against the same target called `r` and recall
  surfaced Task 1's stored episode + marker **verbatim** — cross-task memory confirmed (step 3.4).
- Bogus token → connect raises → caught → continues tools-only (graceful-failure path confirmed).

**Auth-model correction (the one real code change):** the portal issues a *static* Bearer token, not
Keycloak creds — added a `BRAIN_TOKEN` env path that takes priority over Keycloak. See the Brain
integration bullet under "What's built and working" for details.

**Gotcha hit during testing:** appending `BRAIN_TOKEN` to `.env` with `>>` glued it onto the end of
the `ANTHROPIC_API_KEY` value (no trailing newline + `/mnt/c` 9p write quirk), causing a transient
`401 invalid x-api-key`. Fixed by rewriting `.env` with each var on its own line. When editing `.env`
on the 9p mount, prefer the Write tool / a Python rewrite over shell `>>`.

### ✅ 4. Frontend observability rework — DONE 2026-06-01 (NOT yet run end-to-end in the browser)
The core gap: the agent streamed `tool_call` but **never the tool result** — you saw what the agent
tried, never what came back. Fixed end-to-end and the console was rebuilt around a single live view.

**Agent (`agent/main.py`):**
- `tool_call` events now include `id` (the Anthropic `tool_use` id).
- New **`tool_result`** event streamed after each tool executes: `{id, content, is_error}`, paired
  to its call by `id`.
- `done` now carries `status` (`done|error`) + `result`.

**Frontend (`web/`):**
- `lib/types.ts` — `ToolCall` gained `id` + `status` (`pending|done|error`); `name` loosened to
  `string` (brain tools r/s/ss/… aren't in the `ToolName` union).
- `lib/task-context.tsx` — handles `tool_result` (merges onto matching call by `id`); added `goal`,
  `startedAt`, `error`, and a working client-side `stopTask()`. Hardened `onerror` (EventSource
  fires it on normal close too) + unmount cleanup.
- `components/operator/tool-call-item.tsx` — rewritten as a collapsible card (status dot, per-tool
  color accent, spinner while pending, formatted Request + Result panes; auto-expands pending/error).
- `components/operator/live-stream.tsx` (**new**) — auto-following scroll feed + "jump to latest"
  button + "agent is working…" indicator.
- `components/operator/agent-control-panel.tsx` — multi-line Goal (new `components/ui/textarea.tsx`),
  wired Stop button, inline error display.
- `app/(operator)/agent/page.tsx` — now the primary workspace: control + live run stats (elapsed
  timer, counts) left, `LiveStream` with live/idle indicator right.
- Updated `activity-feed.tsx` (multi-line reasoning), `mock-data.ts` (added `id`/`status` to its
  unused-but-typechecked tool fixtures), and the SSE docs in `CLAUDE.md` / `web/AGENTS.md`.

**Verified:** `agent/main.py` `py_compile` clean; `tsc --noEmit` and ESLint both clean on `web/`.
**NOT verified:** no live browser run (Docker/`next dev` needs the Windows-node + LAN-IP setup).
Worth a `docker compose up -d --build tools agent juice-shop` run to watch a real stream.

**Gotcha:** `tsc` flagged a pre-existing **corrupt** generated file `web/.next/dev/types/routes.d.ts`
(truncated line 62 — a `/mnt/c` 9p write quirk from a prior `next dev`). Removed the whole
`web/.next/dev/types/` dir; it regenerates on the next `next dev`/`next build`. Don't chase those
errors as if they're source-level — they're build artifacts.

### ✅ 5. Get the web dev server reachable + stable in the browser — DONE 2026-06-01
The user reported the page "keeps reloading" and "no UI to send messages to the agent." Two distinct
problems, both diagnosed and fixed:

**(a) Wrong URL — not a bug.** `localhost:3000/` is the `(target)` route group: the CTF target stub
("Acme Internal Portal / Coming soon"), which deliberately does **not** link to the operator console.
The agent control panel + live reasoning/tool-call stream are at **`/agent`** (route group
`(operator)`, also `/console`, `/activity`, `/findings`). Nothing was broken there — the user was
looking at `/`.

**(b) Turbopack crash-loop → endless reloads (real bug, FIXED).** The `web` service bind-mounted
`./web:/app` with **no separate volume for `node_modules`**, so the host `web/node_modules` (on the
`/mnt/c` 9p mount, cross-contaminated by a Windows-host `npm install` — `@next/swc-win32-x64-msvc`
mixed in with the linux musl/gnu swc binaries) shadowed the container's install. Turbopack panicked
on every compile (`Failed to write app endpoint /(target)/page → Next.js package not found`),
crash-looped the dev server, dropped the HMR socket → the browser reloaded over and over; compiles
also crawled (~49s).
- **Fix:** added `- /app/node_modules` (anonymous volume) to the `web` service in
  `docker-compose.yml`, then `rm -rf web/node_modules web/.next` on the host and
  `docker compose up -d --force-recreate web`.
- **Result:** clean in-container install (635 pkgs), `✓ Ready in 774ms`, **zero panics**, routes
  serve sub-second after a one-time cold compile (first `/` hit ~42s, then instant). Verified with
  curl + the rendered `/agent` HTML (Target URL / Start run / Live stream / Goal / Run stats markers
  all present).

**(c) "Loads forever" in the browser after the recreate (IPv6, FIXED via workaround).** Server was
healthy (curl from WSL = 200 in <1s) but the **Windows browser** hung. Root cause: Windows resolves
`localhost` → IPv6 `::1`, and Docker Desktop's IPv6 relay (`wslrelay` on `::1:3000`) accepts but
never forwards to the container — it times out. IPv4 works. Reproduced from the Windows side with
`Invoke-WebRequest`: `localhost` and `[::1]` time out, **`127.0.0.1` → 200**.
- **Fix / workaround:** browse **`http://127.0.0.1:3000/agent`** (reliable), or **restart Docker
  Desktop** to rebuild the IPv6 proxy and restore `localhost`. Recreating the `web` container can
  re-trigger the stuck IPv6 relay, so prefer `127.0.0.1` after any recreate.

**Still NOT done:** an actual end-to-end agent run watched live in the browser (click Start run on
`/agent`, confirm reasoning + tool_call + tool_result events stream into the LiveStream). The plumbing
and reachability are now confirmed working — this is the obvious next thing to actually do.

### ✅ 6. Findings verification mechanic — BUILT 2026-06-02 (3 review fixes + live run pending)
The agent now *returns* findings and the harness *verifies* them against the target's ground truth.
**Goal chosen:** verify a returned finding that matches a known Juice Shop vulnerability. Juice Shop's
`GET /api/Challenges` is the ground truth — each challenge's `solved` flag flips to `true` only when
its server-side detector sees the exploit actually succeed. Confirmed live: the API returns
`data[]` with `key`/`name`/`category`/`difficulty`/`solved`.

**Design (Approach A — agent reports → pluggable verifier; chosen with the user):**
- **`agent/verification.py` (NEW)** — a `Verifier` abstraction so other exercises plug in without
  rewiring the loop:
  - `JuiceShopChallengeVerifier` — fetches `/api/Challenges` (3s cache), matches a finding by
    `challenge_key` (exact) else title substring, returns `verified` / `unconfirmed` / `unmatched`,
    or `unverifiable` if the catalog isn't reachable. Also `catalog_text()` for the agent tool.
  - `FlagMatchVerifier` — fallback for non-Juice-Shop targets: `verified` only if a flag was captured.
  - `select_verifier(target_url)` — host-hint selection (**see Fix #2 — too fragile**).
- **`agent/main.py`** — two built-in agent tools handled in-process (NOT forwarded to MCP), added to
  `anthropic_tools` and dispatched in the tool loop:
  - `list_known_vulnerabilities()` → returns the catalog so the agent uses the right `challenge_key`.
  - `report_finding(title, severity, detail, challenge_key?, captured_flag?)` → builds a finding,
    runs `verifier.verify(...)`, emits a new **`{"type":"finding", ...}` SSE event**, appends to
    `tasks[task_id]["findings"]`, and persists to `results/<task_id>/findings.jsonl` (`_persist_finding`,
    best-effort). Returns the verdict text to Claude so it keeps working until VERIFIED.
  - System prompt updated to instruct: list first, then report; keep going if UNCONFIRMED.
- **`docker-compose.yml`** — added `- ./results:/app/results` to the `agent` service (findings persist
  to the repo-root `results/`). `RESULTS_DIR` env (default `/app/results`) overrides.
- **Frontend** — `types.ts` adds `VerificationStatus` + `FindingVerification` and an optional
  `Finding.verification`; `task-context.tsx` handles `finding` events (snake_case→camelCase map),
  exposes a live `findings[]`, resets on `startTask`; `findings-list.tsx` renders a color-coded
  verification badge (verified=emerald/check, unconfirmed=amber, unmatched/unverifiable=muted) with
  the matched challenge name; `/findings` (now `"use client"`) and `/console` show live findings,
  falling back to mock (**see Fix #1**).

**Verified:** agent `py_compile` clean; Juice Shop `/api/Challenges` shape confirmed live.
**NOT verified:** frontend lint/build (no `node_modules` in this worktree) and a real end-to-end run.
**Note:** the old console "Flags captured" / findings-count placeholders were left as-is — out of
scope for this change.

---

## Remaining work (priority order)

### ~~3. Verify the brain integration end-to-end~~ — ✅ DONE 2026-06-01 (see Completed milestones)

`BRAIN_TOKEN` is set in `.env` and brain is live. To re-run the verification later:
`docker compose up -d --build tools agent juice-shop`, start two tasks against the same target, and
confirm the second task's `r` recall surfaces the first task's stored episode.

### 4. Fix 3 code-review findings on the findings mechanic, then run it end-to-end (TOP PRIORITY)

The findings-verification mechanic is implemented (see Completed milestones → step 6). A high-effort
`/code-review` on the uncommitted diff (2026-06-02) surfaced **3 issues to fix before merging**. None
are crash bugs; agent `py_compile` is clean and Juice Shop's `/api/Challenges` was confirmed to return
the expected shape. The frontend lint/build was **NOT** run (this worktree has no `node_modules`; bare
`node` isn't on PATH — needs the in-container or Windows-shim install).

**Fix #1 (medium) — misleading mock fallback during a live run.**
`web/src/app/(operator)/console/page.tsx` (~line 45) and `web/src/app/(operator)/findings/page.tsx`
both do `const findings = liveFindings.length > 0 ? liveFindings : mockFindings`. During a real run
that hasn't produced a finding yet (`status === "running"`, `liveFindings` empty), the UI shows the
fabricated `mockFindings` — including a fake captured flag `CTF{idor-profile-leak}`. The console has
**no** "sample data" disclaimer (the findings page at least labels it `(sample data)`).
- **Fix:** gate the mock fallback on run state — only fall back to mock when no run has started
  (e.g. `taskId === null` from `useTask()`), and show an empty state (`<FindingsList findings={[]} />`)
  once a run is active. Add a sample-data indicator to the console card too. Prefer fixing both pages
  the same way.

**Fix #2 (medium) — verifier selection is a fragile host-substring match, not a capability probe.**
`agent/verification.py` → `select_verifier()` (~line 205) returns `JuiceShopChallengeVerifier` only
when `"juice" in host`. A real Juice Shop reached by IP or an alias (e.g. `http://10.0.0.5:3000`)
falls back to `FlagMatchVerifier`: `list_known_vulnerabilities` returns "no catalog", the agent can't
supply a `challenge_key`, and every genuine exploit is reported `unverifiable` — the core mechanic
silently never runs. (The plan intended a `/api/Challenges` probe, which wasn't implemented.)
- **Fix:** either (a) lazily probe `{base}/api/Challenges` to choose, or (b) simpler — always attempt
  `JuiceShopChallengeVerifier` and let it self-degrade to `unverifiable` when the catalog 404s/errs;
  keep `FlagMatchVerifier` only as a flag-capture supplement. A small composite verifier
  (try challenge API → else flag match) is the cleanest, most extensible form.

**Fix #3 (low) — `in` operator prototype-chain pitfall.**
`web/src/components/operator/tool-call-item.tsx` (~line 44): `const isBrain = tool.name in BRAIN_TOOLS`
also matches inherited `Object.prototype` keys, so a tool named `constructor`/`toString`/
`hasOwnProperty` would be mislabeled as a brain tool with an `undefined` label. Not reachable with the
current tool names, but a latent defect if the MCP tool set grows.
- **Fix:** use `Object.prototype.hasOwnProperty.call(BRAIN_TOOLS, tool.name)` (and the same for the
  `BRAIN_TOOLS[tool.name]` lookup), or back `BRAIN_TOOLS` with a `Map`.

**After the fixes — run it end-to-end (still not done):**
`docker compose up -d --build agent` (recreates the agent to pick up the new `./results:/app/results`
volume + `verification.py`), then from `http://127.0.0.1:3000/agent` start a task: target
`http://juice-shop:3000`, goal e.g. *"Log in as the admin account via SQL injection."* Confirm a
**Verified** badge appears on `/findings` once Juice Shop flips that challenge to `solved`, cross-check
`curl -s http://localhost:3001/api/Challenges/ | jq '.data[] | select(.solved) | {key,name}'`, and
confirm `results/<task_id>/findings.jsonl`. Negative path: a bogus finding should show
**Unconfirmed**/**Unmatched**, not Verified.

> If brain is enabled (step 3), consider also persisting confirmed findings to brain
> (`s(target="episodic", …)`) so they seed recall on future runs — the in-memory store + jsonl don't
> feed back into the agent's memory.

### 5. Add file logging to the agent

Mount `logs/` into the agent container; write structured JSONL to `logs/{task_id}.jsonl`.

In `docker-compose.yml`, add to `agent` service:
```yaml
volumes:
  - ./agent:/app
  - ./logs:/app/logs
```

In `agent/main.py`, open `logs/{task_id}.jsonl` at task start and `json.dumps({"turn": n, "type": ..., ...})` after each event.

### 6. Auth-gate the operator console

`/console`, `/agent`, `/activity`, `/findings` are publicly accessible. Add Next.js middleware:

Create `web/src/middleware.ts`:
```ts
import { NextRequest, NextResponse } from "next/server";
const OPERATOR_TOKEN = process.env.OPERATOR_TOKEN;
export function middleware(req: NextRequest) {
  const token = req.cookies.get("operator_token")?.value;
  if (!OPERATOR_TOKEN || token === OPERATOR_TOKEN) return NextResponse.next();
  // redirect to /login or return 401
}
export const config = { matcher: ["/console/:path*", "/agent/:path*", "/activity/:path*", "/findings/:path*"] };
```

Add `OPERATOR_TOKEN` to `.env.example` and `docker-compose.yml` web service environment.

### 7. Build the target service attack surface

`web/src/app/(target)/page.tsx` is a stub ("Coming soon"). The real CTF needs:
- A login form at `/` (username + password)
- A hard-coded vulnerable credential pair (e.g. `admin` / `admin123` — SQLi-exploitable or plaintext-checkable)
- A `/dashboard` route showing a flag (e.g. `FLAG{acme-ctf-2026}`) gated behind auth
- An exploitable vulnerability the agent can find (SQL injection in login, IDOR on `/api/user/{id}`, etc.)
- A FastAPI or Next.js route handler backing the login

---

## Key files

| File | Purpose |
|------|---------|
| `agent/main.py` | FastAPI harness — all agent logic |
| `agent/Dockerfile` | Python 3.11-slim container |
| `agent/requirements.txt` | fastapi, uvicorn, anthropic, mcp, httpx |
| `tools/server.py` | MCP SSE server — all five tool implementations |
| `tools/Dockerfile` | python:3.11-slim + nmap/nikto/dirb/ffuf |
| `tools/requirements.txt` | mcp, uvicorn, starlette, httpx, sqlmap |
| `docker-compose.yml` | All five services |
| `.env.example` | Copy to `.env`, fill in `ANTHROPIC_API_KEY` |
| `web/next.config.ts` | `/api/*` rewrite rule |
| `web/src/lib/task-context.tsx` | React context — TaskProvider, useTask(), live SSE state |
| `web/src/lib/mock-data.ts` | Mock data — now only a *fallback* before a run produces findings (see Fix #1) |
| `web/src/lib/types.ts` | Domain types — Finding (+ FindingVerification), ActivityEvent, ToolName, etc. |
| `agent/verification.py` | NEW — Verifier abstraction + JuiceShopChallengeVerifier (findings ground truth) |
| `web/src/components/operator/` | Operator console UI components |
| `web/src/app/(operator)/` | Operator pages: /console, /agent, /activity, /findings |
| `web/src/app/(target)/` | CTF target surface (stub — implement in step 6) |

## Environment notes

- **Project path is `/mnt/c/Users/adost/docker-sandbox-agent`.** It was renamed from
  `docker-burp-sandbox-agent` (the "burp" was dropped after Burp Suite was removed). Older agent
  sessions / the harness CWD may still reference the old name — use `docker-sandbox-agent`.
- WSL2 on Windows; Docker runs via WSL; bare `node` is not on PATH — use Windows npm/npx shims
- **Docker was intermittently unreachable from the WSL shell** (`accept4 failed 110` / credential
  errors, `/mnt/c` 9p mount stalls). As of 2026-06-01 it was reachable and the full stack ran fine —
  but if it stalls again, retry or run `docker compose` from a working Docker context.
- **`/mnt/c` 9p mount quirk:** shell `>>` appends to files there can drop/merge writes. Editing
  `.env` with `>>` once glued `BRAIN_TOKEN` onto the `ANTHROPIC_API_KEY` value → 401. Use the Write
  tool or a Python rewrite for files on `/mnt/c`, and verify line-by-line afterward.
- **Web dev server now runs in the `web` Docker container** (not Windows Node). Browse it from
  Windows at **`http://127.0.0.1:3000/agent`** — NOT `localhost:3000`: Windows resolves `localhost`
  → IPv6 `::1`, and Docker Desktop's IPv6 relay to the container black-holes (page "loads forever").
  IPv4 `127.0.0.1` works; restart Docker Desktop to fix `localhost`. (curl from inside WSL uses IPv4,
  so server-side tests look fine even while the browser hangs — don't be fooled.)
- **Do not remove the `web` service's `- /app/node_modules` anonymous volume.** It isolates the
  container's Linux `node_modules` from the host's 9p/Windows-contaminated copy. Without it, Turbopack
  crash-loops (`Next.js package not found`) and the browser reloads endlessly. If node_modules ever
  looks broken, `rm -rf web/node_modules web/.next` on the host and
  `docker compose up -d --force-recreate web`.
- `ANTHROPIC_API_KEY` required in `.env` at repo root before `docker compose up`
- To enable brain, set `BRAIN_TOKEN` in `.env` to the static Bearer token from the Brain portal's MCP
  config snippet (the value after `Authorization: Bearer`). Alternatively set the `KEYCLOAK_*` trio
  (client_credentials). Leave all blank for tools-only. **`BRAIN_TOKEN` is currently set and working.**
  After changing `.env`, recreate the agent: `docker compose up -d agent`.
- Start the stack: `docker compose up -d --build tools agent juice-shop`
- Tail agent logs: `docker compose logs -f agent` — look for "Brain unavailable…" reasoning events
  if brain creds are set but the connection fails.
