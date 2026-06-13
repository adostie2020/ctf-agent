# Handoff: CTF Red-Team Agent Platform

> **2026-06-12: ITPM RATE-LIMIT REDESIGN DESIGNED — no code changes this session. Brainstorm +
> design only; implement the two phases below. Start here.**
>
> ## Problem
>
> On a larger target site, agent runs keep hitting an Anthropic **429 — input tokens per minute
> (ITPM)** rate limit (confirmed with the user as the binding limit; this is the same tier-1
> 30k-ITPM ceiling noted in "Remaining work → 0", now biting on big scans even with brain off).
>
> **Root cause (mechanical, traced in `agent/main.py` `run_agent`):** it's one flat loop with a
> single growing `messages` list (`MAX_TURNS=15`). Every turn re-sends the entire accumulated
> transcript, and MCP tool results are appended **verbatim and untruncated** (`main.py:569–599`).
> The dominant ITPM driver is large tool output — an `ffuf`/`nmap`/`sqlmap`/`nikto` blob gets pinned
> into `messages` and re-transmitted on *every* subsequent turn. Per-request input grows ~quadratically
> over a run, so per-minute input volume blows past ITPM on a large site. (Note: the `tools/server.py`
> 8 KB cap limits a *single* tool's output, but nothing bounds the *accumulated* transcript across turns.)
>
> ## Design decided with the user (via `/brainstorming`)
>
> Build a **brain-backed iterative loop** as the target architecture, shipping a **surgical phase 1
> first**. Constraints the user confirmed: ITPM is the limit; OK to add a second (cheaper) model;
> **brain must do real structural work**, not stay advisory.
>
> **Important correction captured during design:** prompt caching is a **cost/latency** lever, NOT a
> reliable ITPM fix — cached tokens are still transmitted and there's no guarantee they're exempt from
> the ITPM meter. The load-bearing fixes reduce *actual tokens transmitted per minute*. Don't sell
> caching as the ITPM solution.
>
> ### Architecture (two nested loops)
> - **Outer loop = iterations.** Each iteration pursues one bounded sub-goal (e.g. "enumerate
>   endpoints", "test auth on /rest/user", "exploit the SQLi found") with its own *fresh, small*
>   working transcript.
> - **Inner loop = turns within an iteration.** Same Claude↔tool cycle as today, but capped low
>   (~4–6 turns) and operating only on the iteration's small working transcript.
> - **Brain is the spine between iterations.** At iteration end, a cheap model (`claude-haiku-4-5`)
>   distills what happened — confirmed facts, endpoints, candidate vulns, what failed — into brain
>   episodes (`s`) and closes recalled loops (`f`). The next iteration starts fresh and `r`-recalls
>   only what's relevant to its sub-goal. Durable state lives in brain, not the transcript.
> - **Key property:** per-request token count is bounded by ONE iteration's working set, not the whole
>   run's history. That's what holds ITPM flat — turn N stops re-sending the entire run.
> - **Preserve the SSE contract** (`reasoning`/`tool_call`/`tool_result`/`finding`/`done` events) so the
>   operator console keeps working unchanged. Iteration boundaries become extra `reasoning`-style events.
>
> ### Phase 1 — shippable on its own (do this first; it's a prerequisite for the loop)
> Localized changes to tool-result handling + the API-error branch; NO loop restructuring yet, so it
> can merge and run before phase 2 exists.
> 1. **Cap tool outputs at ingestion.** Wrap the MCP `call_tool` result (`main.py:569–574`): if
>    `result_content` exceeds ~6 KB (~1.5K tokens), persist the full blob to
>    `results/<task_id>/tool-<id>.txt` and append only a **compressed** version to `messages`.
> 2. **Haiku compression for over-cap outputs.** One `claude-haiku-4-5` call turns an over-cap blob
>    into salient findings (open ports + services, discovered paths + status codes, injectable params,
>    error signatures) under a fixed token ceiling. Under-cap results pass through untouched. (This is
>    where the "second model" budget is spent.)
> 3. **Survive rate limits instead of erroring.** The 429 branch (`main.py:514–522`) currently marks the
>    whole task `error`. Change to: on `RateLimitError`, read `retry-after` and back off (bounded
>    retries) before failing; also raise the SDK `max_retries`. A transient ITPM spike should pause, not
>    kill, the run. (This supersedes "Remaining work → 0 option 3".)
> 4. **Prompt caching for cost.** Mark the stable prefix (system prompt + tool definitions) with
>    `cache_control`. Cost/latency win only — not an ITPM guarantee. Use the `/claude-api` skill for
>    exact syntax (`claude-sonnet-4-6` supports `cache_control`).
>
> ### Phase 2 — the brain-backed iterative loop (NOT yet fully specced)
> Design approved at the architecture level; the mechanics were **not** finalized this session. The
> implementing agent should design + confirm these before/while building:
> - **Iteration boundaries / sub-goal planner** — how the next sub-goal is chosen (Claude planning step
>   vs. heuristic). Likely a short planning call that reads brain recall + the prior iteration's outcome.
> - **What gets written to vs. recalled from brain** — exact `s` episode shape (`episode_id`, `text`),
>   what `r` queries per iteration, when to `f` (close the loop on a recalled approach).
> - **Reset without dropping live state** — the working transcript resets between iterations; ensure
>   no in-flight finding/exploit state is lost (must be flushed to brain or carried forward explicitly).
> - **Inner-turn cap + termination** — when to end an iteration, when the whole run is "done".
> - Re-enable brain (`.env` line 2 `BRAIN_TOKEN`, `docker compose up -d agent`) — phase 2 requires brain on.
>
> ## Next steps for the implementing session
> 1. **Build + verify phase 1** end-to-end against a large target (watch `docker compose logs -f agent`;
>    confirm tool blobs no longer balloon the transcript, confirm a 429 now backs off instead of erroring,
>    confirm full output is on disk under `results/<task_id>/`). Phase 1 is independently valuable and mergeable.
> 2. **Spec phase 2** (the bullets above), confirm with the user, then implement the iterative loop.
> 3. A formal design doc was NOT written to `docs/superpowers/specs/` this session (user went straight to
>    `/handoff`); write one if you want the full brainstorming artifact before coding phase 2.
>
> ---

> **2026-06-07: DEPLOYMENT PLAN DECIDED — no code changes this session. Implement the plan below
> in the next session. The app still runs locally on WSL2/Docker Desktop as before.**
>
> ## Deployment plan: PC/home-server + Cloudflare Tunnel
>
> **Decision summary (full reasoning in session transcript):**
> - **Only the operator console (`web`) gets a public URL.** `agent`, `tools`, `juice-shop`, and
>   `dvwa` stay on the private `security-net` bridge with **no published ports** — never reachable
>   from outside the host. This matches the current internal networking (containers already talk by
>   name over the bridge; no published ports are required for that).
> - **Hosting: existing PC or home server running docker-compose** — not a VPS, not Vercel. The
>   same `docker-compose.yml` runs unchanged on WSL2/Docker Desktop (PC) or bare Linux (dedicated
>   machine); the PC is a valid starting point and migration is zero-effort later.
> - **Public URL: Cloudflare Tunnel** (free). A `cloudflared` container makes an outbound connection
>   to Cloudflare — **no inbound ports opened on the router at all**. Cloudflare's edge handles TLS
>   and provides `https://console.yourdomain.com`. No reverse proxy config needed.
> - **Auth: Cloudflare Access** (free tier). Sits in front of the tunnel URL in the Cloudflare
>   dashboard — email OTP or Google SSO. Zero code changes to the app. (HANDOFF item 6, the
>   Next.js middleware token, can coexist as a second layer but is not required first.)
>
> ## Exact `docker-compose.yml` changes required
>
> **1. Strip published ports from internal services.** Remove the `ports:` block (or the host-side
> mapping) for `agent`, `tools`, `juice-shop`, and `dvwa`. Containers still reach each other by
> name over `security-net`; stripping `ports:` just closes the host-side hole. The `web` service
> also does not need a published port once the tunnel fronts it — remove its `ports: ["3000:3000"]`
> too (the tunnel reaches `web:3000` over the internal network directly).
>
> **2. Add the `cloudflared` service:**
> ```yaml
> cloudflared:
>   image: cloudflare/cloudflared:latest
>   command: tunnel --no-autoupdate run
>   environment:
>     - TUNNEL_TOKEN=${CLOUDFLARE_TUNNEL_TOKEN}
>   networks:
>     - security-net
>   restart: unless-stopped
> ```
> Add `CLOUDFLARE_TUNNEL_TOKEN=` to `.env` and `.env.example`.
>
> **3. Configure the tunnel in the Cloudflare dashboard** (one-time, no code):
> - Create a tunnel, copy the token → `CLOUDFLARE_TUNNEL_TOKEN` in `.env`.
> - Add a Public Hostname: `console.yourdomain.com` → `http://web:3000`.
> - Enable Cloudflare Access on that hostname (Applications → "self-hosted") — pick email OTP or
>   Google SSO as the auth method. Free on the Zero Trust free tier.
>
> **4. Firewall the host (belt-and-suspenders).** On the server/PC, ensure only SSH (22) is open
> inbound. Since no ports are published to the host after step 1, this is mostly defensive, but
> worth doing explicitly (e.g. `ufw allow 22 && ufw enable`).
>
> ## Cost analysis (decided this session)
>
> | Line item | Cost |
> |-----------|------|
> | Hosting (existing PC/home server) | $0/mo |
> | Cloudflare Tunnel + Access | $0/mo (free tier) |
> | Domain name | ~$10–15/yr (~$1/mo) |
> | Anthropic API — typical run (brain off, ~8 turns) | ~$0.30–0.50/run |
> | Anthropic API — short run (~3–4 turns) | ~$0.10/run |
> | Anthropic API — full cap (15 turns) | ~$0.85/run |
>
> **The API cost is the dominant variable cost** and scales directly with run frequency. The
> current code has **no prompt caching** — adding `cache_control` to the system prompt + tool
> schemas would cut input costs ~10× (cached reads: $0.30/M vs $3/M) and ease the tier-1 30k
> token/min rate-limit that's currently forcing brain off. This is the **highest-leverage
> pre-deploy code change** and should be done alongside or before the compose changes.
> The `claude-api` skill (`/claude-api`) covers the exact implementation.
>
> ## Incremental path
>
> 1. **Now (PC/WSL2):** make the compose changes above + set up the Cloudflare tunnel → public URL
>    works from the existing PC. WSL2 quirks (`127.0.0.1` vs `localhost`, etc.) are local-only and
>    do not affect users hitting the public URL through Cloudflare.
> 2. **Later (dedicated machine):** `git clone` + copy `.env` + `docker compose up -d`. Zero
>    compose changes. The tunnel token travels in `.env`. The dedicated machine eliminates the
>    WSL2 quirks and is always-on.
>
> ## Next steps for the implementing session
>
> 1. **Edit `docker-compose.yml`:** strip `ports:` from `agent`, `tools`, `juice-shop`, `dvwa`,
>    and `web`; add the `cloudflared` service block above.
> 2. **Edit `.env` + `.env.example`:** add `CLOUDFLARE_TUNNEL_TOKEN=` line.
> 3. **Cloudflare dashboard (manual):** create tunnel → copy token → configure hostname
>    `console.yourdomain.com → http://web:3000` → enable Access.
> 4. **Test locally first:** `docker compose up -d` → verify containers come up, verify `web` is
>    still reachable internally (`docker compose exec agent curl http://web:3000`), verify the
>    tunnel is connected (`docker compose logs cloudflared`), browse the public URL.
> 5. **(Recommended, same session) Add prompt caching** to `agent/main.py` — use `/claude-api`
>    skill for the implementation. Cuts per-run API cost ~5–10× and relieves the tier-1 rate limit.
> 6. **After deploy:** run end-to-end test per the 2026-06-04 banner below (juice-shop SQLi run,
>    verify findings + run summary card). This was the pending live test before this deploy session.
>
> ---

> **2026-06-04 (LATEST — session 2): BOTH 2026-06-04 FIXES IMPLEMENTED, CODE-REVIEWED, MERGED to
> `master` (commit `3c43188`). Static checks pass; NO live end-to-end run yet. Your job: run it
> end-to-end and iterate. Start here.**
>
> The two root causes from the 2026-06-04 (session 1) banner below — "findings never reach the UI"
> and "run summary dropped" — are now **fixed in code**. Built in two parallel sub-agent worktrees,
> reviewed with a high-effort `/code-review`, merged by hand into `master`, then the worktrees/branches
> were removed.
>
> **What shipped (commit `3c43188`, 5 files):**
> - **Fix 1 — serve persisted findings.** New `GET /tasks/{id}/findings` in `agent/main.py` (right after
>   `get_task`, ~`:119`) reads `results/<id>/findings.jsonl`, falls back to in-memory
>   `tasks[id]["findings"]`, 404s on unknown task. Frontend (`web/src/lib/task-context.tsx`): extracted a
>   module-level `mapFinding()` (snake→camel) reused by both the SSE `finding` handler and a new hydrate
>   step; on the SSE `done` event it `fetch`es the endpoint and merges by `id` (`mergeFindings()`), so a
>   late/reconnecting console reconciles against disk. **Caveat:** this does NOT survive a *hard browser
>   reload* — `taskId` is in-memory React state (not persisted), so after F5 there's no id to hydrate
>   from. The original plan's `taskId`-keyed `useEffect` was REMOVED in review because it was dead (only
>   fired at task start with zero findings). True reload-recovery still needs `taskId` persistence (see
>   Next steps).
> - **Fix 2 — show the run summary.** Backend: `run_agent` now tracks `ended_cleanly`; on a turn-cap exit
>   (loop exhausted `MAX_TURNS`, not `end_turn`) it makes ONE tools-free Claude call to write a wrap-up and
>   stores it as `result` (`main.py` ~`:508-530`). Frontend: `useTask()` exposes `result`; a shared
>   `web/src/components/operator/run-summary-card.tsx` renders it on `/agent` and `/console` when
>   `status === "idle"`; the terminal `done` system event now shows the summary instead of "Run complete."
>
> **Code-review caught + fixed a real bug before merge:** the turn-cap summary first appended a *second
> consecutive `user` message* → Anthropic API requires alternating roles → **400, silently swallowed by
> `except anthropic.APIError`** → the feature would have been dead on its main (mid-tool-use) path. Fixed:
> the prompt is appended to the *trailing* `user` turn (as a text block alongside the tool_results), and
> the summary call now passes `system=_build_system_prompt(brain_enabled)`.
>
> **Verified (static only):** `py_compile agent/main.py` ✅; `tsc --noEmit` ✅ and `eslint src` ✅ (run
> inside the `web` container); new route registered + returns 404 for unknown ids (`openapi.json` +
> `curl`). **NOT verified:** a real browser/SSE run producing live findings + a summary card; the
> turn-cap summary path (needs a run that actually exhausts `MAX_TURNS=15`).
>
> **Stack state:** all 5 services were brought up this session (`docker compose up -d web` pulled up
> `tools`+`agent` too); `agent` was restarted to load the new route. **Brain still DISABLED** (`.env`
> line 2 commented). `ANTHROPIC_API_KEY` untouched. Browse `http://127.0.0.1:3000/agent`.
>
> **Next steps (for testing + iteration):**
> 1. **Run it end-to-end.** `http://127.0.0.1:3000/agent` → target `http://juice-shop:3000`, goal
>    *"Log in as admin via SQL injection."* Watch findings stream + verify a **Run summary** card appears
>    at the end (and the summary text in the activity feed). Confirm `GET /api/tasks/<id>/findings` returns
>    the same list as `results/<id>/findings.jsonl`.
> 2. **Exercise the turn-cap path.** Give a broad/hard goal so the loop hits `MAX_TURNS=15` without
>    `end_turn`; confirm the wrap-up summary is coherent (not a mid-task line) and that NO 400 occurs
>    (tail `docker compose logs -f agent`). This is the path the review bug lived on — prove it works live.
> 3. **(Optional) Real reload-recovery.** Persist `taskId` (e.g. `sessionStorage`) and rehydrate findings
>    +status on mount, so a hard refresh restores the run. This is the only piece of "fix (a)" not yet
>    delivered. The durable read endpoint already exists; only the client-side id persistence is missing.
> 4. **(Deferred, bigger) SSE replay** — handoff fix (d): buffer events per task so a reconnecting stream
>    replays. Addresses the root single-consumer-queue design (also Bug A in "Remaining work → 4").
>
> ---
> **2026-06-04 (session 1): A REAL RUN SUCCEEDED — findings persist to disk but never reach the UI, and
> no run summary is shown. Diagnosis only, no code changes. [Both root causes below are now FIXED — see
> the session-2 banner above.]**
>
> Context: user reported "the agent found a flag, but no changes were made to findings and a final
> summary was not created." Investigated the latest run's durable artifact + the full agent→SSE→
> frontend path. (Container stdout logs were gone — the stack had been torn down — but
> `results/<task_id>/findings.jsonl` survives and tells the story.)
>
> **What the run actually did (GOOD NEWS — the pipeline works):**
> `results/21300cdb-3279-4450-b428-f1b52f3ac652/findings.jsonl` holds **7 findings, all persisted**,
> **4 ground-truth VERIFIED** via the Juice Shop challenge API: Login Admin (`' OR 1=1--`, critical),
> Login Bender, Login Jim, Login MC SafeSearch (real pw "Mr. N00dles"). 3 unconfirmed (Score Board,
> SQLi rapper, Christmas Special). So `report_finding` + the verifier mechanic **work end-to-end** and
> persist correctly. NOTE: `captured_flag` is `null` on every finding — it *solved challenges* (verified
> via `/api/Challenges`), it did not record a literal flag string. "Found a flag" = solved challenges.
>
> **Prior open items now RESOLVED by recent commits (verified in current code):**
> - Fix #1 (mock-data fallback) — **DONE.** `findings/page.tsx` and `console/page.tsx` now read
>   `useTask().findings` directly, no `mockFindings` fallback (commit "Remove mock findings fallback…").
> - "`result` never set on success" (old 2026-06-03 session-1 banner) — **DONE.** `main.py:487` now sets
>   `result = last_assistant_text or "Run completed."` (commit "Store agent's last assistant text…").
>
> **NEW root causes for "findings UI empty + no summary" (code-traced, not yet fixed):**
> 1. **Findings can't be re-loaded and a late console sees nothing.** The findings array is *ephemeral
>    React state* fed only by live SSE `finding` events (`task-context.tsx:191`). There is **no
>    `GET …/findings` endpoint** — the agent persists `findings.jsonl` but exposes no read path, and the
>    client never hydrates from the server. Worse, the SSE queue is a **single `asyncio.Queue`,
>    single-consumer, non-replaying** (`main.py:303`): events drain once. A page reload, a reconnect, or
>    opening the console *after* findings were emitted → those events are gone → empty findings page even
>    though 7 are on disk. This is the most likely cause of "no changes were made to findings."
> 2. **The run summary is dropped on BOTH ends.** Backend: the loop (`main.py:382`, `MAX_TURNS=15`) ends
>    on `end_turn` *or* by exhausting the turn cap; on cap-exhaustion `result` = the last text block
>    (often a mid-task "let me try next…", not a wrap-up) and there's **no post-loop "write a summary"
>    step.** Frontend: the `done` handler **discards `parsed.result` on success** — it only renders
>    "Run complete." and uses `result` solely on the error path (`task-context.tsx:124-135`). So even a
>    good summary never reaches the UI.
>
> **Proposed fixes (NOT applied; priority order):**
> (a) add `GET /tasks/{id}/findings` (read `findings.jsonl`) + hydrate `task-context` on mount/`done`
>     — fixes the empty findings page; (b) render `result` as the run summary on the success path, not
>     just on error; (c) backend: if the loop hit the turn cap, do one final summary call and store it
>     as `result`; (d) optional: buffer SSE events server-side so a reconnecting console replays the run.
> Note: this overlaps Bug A in "Remaining work → 4" (reconnect to a dead queue) — the same
> single-consumer-queue design is behind both symptoms; consider fixing the stream model once.
> Stack state otherwise unchanged (brain disabled, `.env` line 2 commented).
>
> ---
> **2026-06-03 (session 2): FINDINGS PIPELINE MERGED + "NEVER FINISHING" BUG DIAGNOSED.**
> The findings-verification mechanic (worktree branch) was merged into `master`. The prior code-review
> findings (Fix #1–#3 from the previous session) are **still unresolved**. Additionally, a new
> symptom is confirmed: **the frontend shows the agent as permanently "running" — the UI timer never
> stops and the status badge never leaves "Running."** Two specific bugs have been code-traced (not
> yet reproduced in a live run) and are described in **Remaining work → 4** below. **Start there.**
>
> Stack state: all 5 services are up; brain is **disabled** (`.env` line 2 commented). Browse
> `http://127.0.0.1:3000/agent` to reproduce. No code was changed this session — this is analysis only.
>
> ---
> **2026-06-03 (LATEST session — session 1): DIAGNOSIS ONLY — no code changes. The latest frontend run
> "failed" functionally: every tool call returned 404 and it found nothing. Root cause: the run's
> tool calls hit the TOOLS MCP SERVER ITSELF (`127.0.0.1:9876`), not Juice Shop. Read this first.**
>
> The user reported "many 404 responses from tool calls and no findings" on `/agent`. Confirmed and
> diagnosed (made no edits — investigation only):
>
> 1. **Backend reported success, so the UI showed a *completed* run, not an errored one.** The latest
>    task (`0aafe51d…`) ended `status: "done"`, `result: null`. So `task-context.tsx` treated it as a
>    normal finish — but every `tool_result` was a 404 and nothing was found.
> 2. **PRIMARY CAUSE — tool calls went to the wrong host.** The `tools` container logged **18,518**
>    requests from `127.0.0.1` to its **own** uvicorn (port 9876), all 404. The paths are a signature:
>    the full dirb `common.txt` wordlist (= `ffuf` fuzzing) plus curated Juice Shop paths
>    `/products`, `/api/users`, `/graphql`, `/rest/...` (= manual `http_request` probes) — all aimed at
>    `http://127.0.0.1:9876/…`, which only serves `/sse` + `/messages/` and 404s everything else.
>    **The failed run was driven with a `target_url` whose base resolved to `localhost`/`127.0.0.1:9876`
>    (the MCP tools port) instead of `http://juice-shop:3000`.** The exact submitted string is
>    unrecoverable (tasks are in-memory only; `logs/` file logging still unwired — see Remaining → 5),
>    but the network evidence is unambiguous.
> 3. **The agent code is NOT at fault — it honors `target_url` verbatim.** Reproduced: a fresh run with
>    `target_url=http://juice-shop:3000` produced correct calls (`nmap juice-shop`,
>    `nikto http://juice-shop:3000`). And `juice-shop:3000` IS reachable from the tools container
>    (verified `httpx.get` → 200, 75 KB). So the target and connectivity are fine; only the bad run's
>    target base was wrong.
> 4. **SECONDARY CAUSE — there is no findings pipeline, so "no findings" is partly structural.** Even a
>    correctly-targeted run shows nothing in `/findings`: `run_agent` sets `status="done"` but **never
>    sets `result`** (`main.py:343` — stays `null`; `result` is only set on errors at `:271`/`:356`),
>    and it emits no `finding` events. `/findings` is still mock data. This is exactly Remaining → 4.
>
> **Suggested fixes (proposed, NOT applied):** (a) guard/normalize `target_url` in `create_task` so a
> run can't be pointed at the harness ports, and echo the resolved target back in the stream; (b) set a
> `result` summary on success; (c) wire real findings (Remaining → 4). State otherwise unchanged from
> the 2026-06-02 banner below (brain still disabled, all 5 services up).
>
> ---
> **2026-06-02 (prior session): the streaming fixes are now APPLIED + VERIFIED, and a full
> multi-turn run streams end-to-end to `done`. Read this first.**
> Live streaming works. The earlier "no streaming in the browser" was a chain of issues, now
> resolved in order:
> 1. **APPLIED & VERIFIED — the three streaming fixes from the prior banner** (agent done-status
>    guard, tools SSE disconnect guard, default port `3001`→`3000`). A run no longer silently
>    flips to `error` on teardown, and the tools server no longer throws on disconnect. See
>    "Completed milestones → step 7".
> 2. **Found the real cause of `unhandled errors in a TaskGroup`: it was masking the actual error.**
>    Claude API calls run inside the MCP clients' anyio task groups, so any error (API/billing/rate
>    limit) reached the handler doubly-wrapped as an opaque `ExceptionGroup`. **Fixed**: added
>    `_root_causes()` to unwrap ExceptionGroups + a try/except around `messages.create` that emits a
>    clean error event. Errors now reach the console readable. (`agent/main.py`)
> 3. **The actual run blockers were ANTHROPIC ACCOUNT limits, not code:** first a 400 *"credit
>    balance too low"* (user topped up → fixed), then a **429 rate limit (tier-1: 30,000 input
>    tokens/min)** hit on turn 2. The 429 was driven by the **brain recall payload** + 12 tool
>    schemas inflating the request past 30k.
> 4. **CONFIRMED a full run works with brain DISABLED** — 4 reasoning turns, 7 paired
>    tool_call/tool_result, clean `done`, ~46s, through the `:3000` proxy. So the pipeline is sound;
>    brain-on at tier-1 is what trips the 429.
>
> **⚠️ CURRENT STATE LEFT FOR YOU:** `BRAIN_TOKEN` in `.env` (line 2) is **commented out** →
> **brain is DISABLED**, and the agent container was recreated to pick that up. The `ANTHROPIC_API_KEY`
> line is untouched. All 5 services are up. Browse `http://127.0.0.1:3000/agent` and Start run — it
> streams to `done`. **To re-enable brain:** uncomment `.env` line 2 + `docker compose up -d agent`
> — but that re-introduces the 429 at tier-1 (mitigations in "Remaining work → 0").
>
> ---
> **2026-06-02 (earlier same day): SSE stream verified end-to-end through the proxy — found two
> real bugs behind "no streaming in the browser." (Now fixed — see the LATEST banner above.)**
> The full stack was brought up fresh (`docker compose up -d --build`, all 5 services healthy) and the
> live SSE stream was confirmed working through the exact browser path (`:3000` → `/api/*` proxy):
> events arrive **incrementally, not buffered** (timestamped curl: reasoning/tool_call/tool_result land
> seconds apart, ending in `done`). So the API + Next.js proxy are NOT the problem. The user still saw
> "no streaming," and the diagnosis found:
> 1. **The user's actual browser run CRASHED** — task status `error`,
>    `"unhandled errors in a TaskGroup (1 sub-exception)"`. It errored before emitting visible events,
>    so the UI looked dead. This correlates with the `tools` MCP server throwing
>    `TypeError: 'NoneType' object is not callable` on stream-client disconnect. **The prior handoff
>    called that exception "known harmless log noise" — that's WRONG: it can kill a run.** Top fix.
> 2. **Default target port is wrong.** The control panel + `mock-data.ts` default to
>    `http://juice-shop:3001`, but inside `security-net` juice-shop listens on **3000** (3001 is only
>    the host port mapping). The agent burns ~22s running nmap to discover this before it pivots.
> 3. **First event takes ~9s and arrives bursty** because each turn is a *full, non-streaming* Claude
>    completion (no token-by-token). The page sits on "running" with nothing visible, then bursts.
> See "Completed milestones → step 6" for the full evidence and "Remaining work → 3" for the fixes.
> Fixes were diagnosed and proposed but **NOT yet applied** (user invoked /handoff before approving).
>
> **2026-06-01: the web dev server is now reachable and stable in the browser.**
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

**~~Known harmless log noise~~ — RECLASSIFIED 2026-06-02 as a real bug:** `TypeError: 'NoneType'
object is not callable` from the `/sse` route teardown on SSE client disconnect (Starlette disconnect
race on `request._send`). Often fires harmlessly *after* a tool result is delivered — BUT this session
found it can also bubble up into the agent's MCP session as `"unhandled errors in a TaskGroup"` and
**kill the whole run** (the user's browser task errored this way → no visible streaming). Needs a real
fix in `tools/server.py` and/or resilience in `agent/main.py`. See step 6 + Remaining work → 3.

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
**Update 2026-06-02:** the SSE stream is now verified through the proxy (step 6), but a real
end-to-end *browser* run still needs the step-6 fixes first (the user's browser run crashed).

### ✅/⚠️ 6. Verify the live SSE stream + diagnose "no streaming in the browser" — DONE 2026-06-02

Brought the full stack up fresh: `docker compose up -d --build` → all 5 containers running
(agent:8000, tools:9876, web:3000, juice-shop:3001, dvwa:8081). The `web` service runs
`npm install && npm run build && npm start` (prod build, per the compose comment) — **this takes
~7 min cold** on this WSL2/9p box (npm install ~4 min silent → `next build` compiles in ~54s →
`next start` ready in ~6s). Be patient; poll `/agent` for HTTP 200, don't assume it hung.

**SSE verified working end-to-end (the API is fine):**
- Direct (`:8000`) and proxied (`:3000` → `/api/*`, the browser path) streams both deliver
  `reasoning` / `tool_call` / `tool_result` (paired by `id`) / `done`.
- Timestamped curl through the proxy proved events arrive **incrementally, not buffered** — e.g.
  `+9s` first reasoning, `+14s` next turn, `+26s` nmap result, `+31s`/`+36s` more. So Next.js
  rewrites do NOT buffer SSE.
- Brain is live (`BRAIN_TOKEN` set): the first `tool_call` every run is an `r` recall pulling prior
  Juice Shop sessions.

**Why the user saw "no streaming" — three findings (evidence above in the top banner):**
1. **The run crashed.** Their task `c4e7c0b4` → `status: error`,
   `"unhandled errors in a TaskGroup (1 sub-exception)"`, correlated with the `tools` server
   `TypeError: 'NoneType' object is not callable`. A fast crash before visible events = blank UI.
2. **Wrong default port** (`juice-shop:3001` vs in-net `3000`) → ~22s of nmap before the agent pivots.
3. **~9s to first event + bursty** (non-streaming full completion per turn).

How to reproduce the diagnosis quickly (no browser needed):
```bash
# POST through the proxy exactly like the browser, then timestamp each SSE line:
TID=$(curl -s -X POST http://127.0.0.1:3000/api/tasks -H 'Content-Type: application/json' \
  -d '{"target_url":"http://juice-shop:3000","goal":"Fetch homepage, report server header."}' \
  | python3 -c "import sys,json;print(json.load(sys.stdin)['task_id'])")
curl -s --max-time 45 -N "http://127.0.0.1:3000/api/tasks/$TID/stream" \
  | while IFS= read -r l; do [ -n "$l" ] && printf '[%s] %s\n' "$(date +%H:%M:%S)" "${l:0:100}"; done
# Check a crashed task's status:  curl -s http://127.0.0.1:8000/tasks/<id> | python3 -m json.tool
```

### ✅ 7. Apply + verify the streaming fixes; surface real errors; isolate the 429 — DONE 2026-06-02

Applied the three fixes from milestone 6, then chased the run failures to their real (non-code)
cause. All edits live in `agent/main.py` + `tools/server.py` + the web control panel.

**Fixes applied (`agent/main.py`):**
- **Done-status guard:** `tasks[task_id]["status"] = "done"` moved *inside* the `AsyncExitStack`
  block and gated on `status == "running"`; the outer `except` only records an error if status is
  still `"running"`. A teardown-race exception can no longer flip a finished run to `error`, and a
  cleanly-reported in-loop error is never clobbered by the opaque TaskGroup wrapper.
- **`_root_causes(exc)` helper (new):** recursively flattens anyio `ExceptionGroup`s to their leaf
  exceptions; the `except` reports those instead of `"unhandled errors in a TaskGroup"`.
- **try/except around `client.messages.create`:** catches `anthropic.APIError`, emits a clean
  `reasoning` event (`"Claude API error: …"`) + sets the task result, and breaks — so API/billing/
  rate-limit errors reach the console readable instead of wrapped by the MCP task groups.

**Fix applied (`tools/server.py`):** `handle_sse` now wraps `connect_sse` in `try/except Exception`
and returns `Response(204)`, so an SSE client disconnect is a clean close, not the
`TypeError: 'NoneType' object is not callable` ASGI exception. (`except Exception` does not swallow
`CancelledError`.) Added `from starlette.responses import Response`.

**Fix applied (web):** default target `http://juice-shop:3001` → `:3000` in
`agent-control-panel.tsx` (useState default + placeholder) and the cosmetic `mock-data.ts` fixtures.

**Root-cause chain found (none were code bugs after the above):**
1. Run silently → `error` on teardown → fixed by the done-status guard.
2. `"unhandled errors in a TaskGroup"` was *masking* the real error → fixed by `_root_causes` +
   the API-error try/except. Unwrapped, it read: **HTTP 400 "Your credit balance is too low."**
3. User topped up credits → next failure was **HTTP 429 rate_limit_error: "would exceed your org's
   rate limit of 30,000 input tokens per minute" (claude-sonnet-4-6)**, hit on **turn 2**. Driven
   by the **brain `r` recall payload + 12 tool schemas** inflating the request past tier-1's 30k.

**Verified:** with `BRAIN_TOKEN` commented out (brain disabled) + agent recreated, a heavier goal
ran **4 reasoning turns / 7 paired tool_call+tool_result / clean `done`** in ~46s through the
`:3000` proxy — no 429, no error. `py_compile` clean on both Python files. Streaming pipeline is
sound; brain-on at tier-1 is what trips the 429.

> **Container note:** `agent`/`tools`/`web` bind-mount their source; code changes are picked up by
> `docker compose up -d <svc>` (recreate) or `restart`. Changing `.env` requires `up -d agent`
> (recreate) to re-read env — `restart` alone does NOT reload env vars.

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

### 0. (If you want brain back on) beat the tier-1 429 — only blocker to a brain-enabled run

Brain is currently **disabled** (`.env` line 2 commented). A brain-enabled run streams fine but
errors on turn 2 with a 429 because the recall payload + tool schemas exceed **30,000 input
tokens/min** (Anthropic usage tier 1). Pick one:

1. **Raise the usage tier** (add credits at console.anthropic.com → Billing). Zero code; simplest.
2. **Cap the brain recall size** (`agent/main.py`) — trim the `r` tool result and/or older history
   before re-sending so a turn stays well under 30k. Keeps brain on at tier-1.
3. **Add 429 backoff/retry** around `client.messages.create` (respect `Retry-After`) so the agent
   waits out the per-minute window instead of erroring. Slower but completes at tier-1.

To re-enable brain: uncomment `.env` line 2, `docker compose up -d agent`.

### 0b. (Optional, bigger) Stream Claude tokens

In `run_agent`, switch to `client.messages.stream` so the first reasoning text appears within ~1s
instead of arriving in a ~9s burst. Deferred this session (user chose core-fix-only). Removes the
"frozen on running" feel; not required for correctness.

### ~~3. Verify the brain integration end-to-end~~ — ✅ DONE 2026-06-01 (see Completed milestones)

`BRAIN_TOKEN` is set in `.env` and brain is live. To re-run the verification later:
`docker compose up -d --build tools agent juice-shop`, start two tasks against the same target, and
confirm the second task's `r` recall surfaces the first task's stored episode.

### 4. Fix the "agent never finishing" UI bug + 3 code-review findings + run end-to-end (TOP PRIORITY)

The findings-verification mechanic is implemented and merged (see Completed milestones → step 6).
The **observed symptom** (reported 2026-06-03): the frontend shows the agent as permanently "running" —
the timer keeps counting, the green "live" dot keeps pulsing, the StatusBadge stays "Running" —
even after the backend run has finished. A live browser test was **not** done this session; the
diagnosis below is from code-tracing only. **Reproduce first, then fix.**

#### Bug A — EventSource reconnects to a dead queue (most likely cause of "running forever")

**Location:** `web/src/lib/task-context.tsx` `onerror` handler + `agent/main.py` `event_generator`.

When the agent finishes, the SSE generator puts `None` in the queue, yields the `done` event, and
returns. The HTTP connection closes. The browser's EventSource auto-reconnects (it does this whenever
the server closes a stream). On reconnect, a *new* `event_generator` coroutine starts. It finds
`tasks[task_id]["queue"]` is not `None` (the old queue is still there), skips the setup wait, then
calls `await queue.get()` on the now-**empty** queue. **That call hangs forever.** The browser is
connected to a stream that will never produce another event, so status stays `"running"` forever.

The fix: in the `done` handler in `task-context.tsx`, calling `es.close()` should prevent the
auto-reconnect if it happens synchronously before the EventSource schedules the reconnect. In
practice this is timing-dependent. The reliable fix is one of:
- (a) **Backend**: set `tasks[task_id]["queue"] = None` after `run_agent` finishes (before teardown),
  so a reconnected `event_generator` re-enters the "wait for queue" loop, which will never resolve —
  and the browser's reconnect delay + a server-sent `204` or closed connection kills it cleanly. OR
- (b) **Backend**: have `event_generator` check `tasks[task_id]["status"]` after getting `None`
  and refuse reconnects to finished tasks with an immediate `done` event. Current code already reads
  the status when yielding `done`, so a new connection that finds status already `"done"` or `"error"`
  could just immediately yield a `done` event and close. OR
- (c) **Frontend**: clear `taskId` after receiving `done`, so any stale EventSource from a reconnect
  is for a task the frontend considers finished.

**Approach (b) is the cleanest single-file fix** — add a guard at the top of `event_generator`:
```python
async def event_generator():
    # Fast-path: task already finished before the stream was opened (covers reconnects).
    t = tasks[task_id]
    if t["status"] in ("done", "error"):
        done_event = json.dumps({"type": "done", "status": t["status"], "result": t.get("result")})
        yield f"data: {done_event}\n\n"
        return
    while t["queue"] is None:
        await asyncio.sleep(0.05)
    ...
```

#### Bug B — `onerror` → `done` race can flip status to "error" then "idle" (or stay "error")

**Location:** `web/src/lib/task-context.tsx` `onerror` and `onmessage` handlers.

When the stream closes normally (after `done`), EventSource fires `onerror` because the connection
dropped. The `onerror` handler does `setStatus((s) => s === "running" ? "error" : s)`. React 18
batches updates within a JS event callback, but `onmessage` and `onerror` are separate callbacks.
If `onerror` fires after `onmessage` (the common case), the functional updater sees the already-queued
`"idle"` as the pending state and returns `"idle"` — no problem. But if `onerror` fires *first* (the
connection close arrives before the `done` payload is parsed), status flips to `"error"`, and the
`done` handler then corrects it to `"idle"`. The UI flashes "Error" briefly before settling on "Idle".

The fix: track whether `done` was already received in a ref so `onerror` can skip its error branch:
```typescript
const doneReceivedRef = React.useRef(false);
// in onmessage, type === "done": set doneReceivedRef.current = true before calling es.close()
// in onerror: if (doneReceivedRef.current) { es.close(); return; }
```

#### Remaining code-review findings (from 2026-06-02 review — still unresolved)

A high-effort `/code-review` on the findings mechanic diff surfaced **3 issues to fix**. None are
crash bugs; agent `py_compile` is clean and Juice Shop's `/api/Challenges` was confirmed to return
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

**After the fixes — run it end-to-end:**

```bash
docker compose up -d --build agent   # pick up code changes
```

Then from `http://127.0.0.1:3000/agent`:
1. Start a task: target `http://juice-shop:3000`, goal *"Log in as admin via SQL injection."*
2. **Watch status transitions**: Running → (events stream in) → Idle. Timer must stop. "live" dot goes grey.
3. **Check `/findings`**: a **Verified** badge should appear once Juice Shop flips that challenge to `solved`.
4. Cross-check: `curl -s http://localhost:3001/api/Challenges/ | python3 -c "import sys,json; [print(c['key'],c['name']) for c in json.load(sys.stdin)['data'] if c['solved']]"`
5. Confirm `results/<task_id>/findings.jsonl` was written.
6. Negative path: a finding where the agent didn't actually exploit the challenge should show **Unconfirmed**/**Unmatched**, not Verified.

> If brain is enabled, consider also persisting confirmed findings to brain
> (`s(target="episodic", …)`) so they seed recall on future runs — the in-memory store + jsonl don't
> feed back into the agent's memory.

### 4b. Guard `target_url` + return a `result` on success (from 2026-06-03 diagnosis)

The latest frontend run found nothing because its tool calls hit the tools MCP server (`127.0.0.1:9876`)
instead of Juice Shop, yet it still reported `done`/`result: null`. Two small hardening fixes:
- **Validate/normalize `target_url` in `create_task`** (`agent/main.py`): reject or flag a target that
  resolves to the harness itself (the tools `:9876` or agent `:8000` ports, or bare `localhost`/
  `127.0.0.1`), and **echo the resolved target back as the first stream event** so the operator can see
  what's actually being attacked. This alone would have made the failure obvious immediately.
- **Set `result` on the success path** (`main.py:343`): populate it with the agent's final assistant
  text (or a short summary) so a `done` run isn't blank in `GET /tasks/{id}` and the console.
This pairs naturally with the findings work in item 4.

> **Update 2026-06-04:** the "set `result` on success" half is **DONE** — `main.py:487` now stores
> `result = last_assistant_text or "Run completed."`. The `target_url` guard half is **still open**.

### 4c. Serve persisted findings + show the run summary — ✅ DONE 2026-06-04 (session 2, commit `3c43188`)

**Implemented, code-reviewed, merged — see the top banner.** All three core pieces shipped:
- ✅ **`GET /tasks/{id}/findings`** (`agent/main.py`, reads `findings.jsonl` w/ in-memory fallback) +
  frontend hydrate-and-merge-by-id on the `done` event (`task-context.tsx`, `mapFinding`/`mergeFindings`).
- ✅ **Render the run summary on success** — `useTask()` exposes `result`; shared `RunSummaryCard` on
  `/agent` + `/console`; `done` event surfaces the summary text.
- ✅ **Backend summary on turn-cap** — `run_agent` tracks `ended_cleanly` and does one tools-free
  summarize call on cap-exit (review fixed a consecutive-`user`-message 400 in this path).
- ⬜ **Still open:** (1) hard-reload recovery needs `taskId` persistence (the read endpoint exists; only
  client-side id persistence is missing); (2) **optional** SSE event buffering/replay per task — root
  single-consumer-queue design, also Bug A in item 4. **NOT yet run live end-to-end** — top next step.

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
