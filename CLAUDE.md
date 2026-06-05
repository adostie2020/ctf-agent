# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

> **Status: monorepo assembled, agent implemented, not yet run end-to-end. Operator console runs on mock data.** The repo contains: (1) `web/` — Next.js 16 frontend (CTF target surface + operator console, frontend-only with mock data, proxies `/api/*` to the agent); (2) `agent/` — FastAPI harness with a working Claude + MCP agentic loop (`main.py`, `Dockerfile`, `requirements.txt`); (3) `tools/` — Python MCP SSE server exposing nmap, sqlmap, ffuf, nikto, and http_request as tools (`server.py`, `Dockerfile`, `requirements.txt`); (4) `amnesia-labs-plugins/` — the `brain` Claude Code plugin; and (5) a top-level `docker-compose.yml` orchestrating all five services (tools, agent, web, juice-shop, dvwa). Keep this distinction accurate as things change.

## Project purpose

This repo is being assembled into a platform for **authorized, isolated vulnerability research**. An LLM agent — equipped with security tooling (via MCP) and `brain` persistent memory — autonomously discovers and exploits vulnerabilities in deliberately vulnerable target services (Juice Shop, DVWA). The operator console observes the agent's reasoning, tool calls, and findings in real time.

Scope boundaries (these are what make the exercise legitimate — keep them true):

- **Targets are organizer-owned and deliberately vulnerable.** No real third-party, customer, or public systems are ever in scope.
- The environment is isolated and all participants consent.

If a future task drifts outside these boundaries — targeting systems the organizers don't own — stop and confirm before proceeding, because that would no longer be the authorized exercise this project is scoped to.

## CTF frontend (`web/`)

A **Next.js 16 + TypeScript** app (App Router, Tailwind v4, shadcn/ui — the `base-nova` style, which is built on **Base UI**, not Radix). **Frontend-only scaffold**: every view runs on mock data from `src/lib/mock-data.ts`; there is no backend yet.

Two intentionally separated surfaces via route groups:

- **`src/app/(target)/`** — served at `/`. Placeholder for the target attack surface (no real attack surface or auth yet).
- **`src/app/(operator)/`** — served at `/console`, `/agent`, `/activity`, `/findings`. Control & observability for the red-team agent harness (status/controls, reasoning + security tool MCP-call feed, vulnerability findings). Forced dark theme.

Security: the operator console must **not** be reachable by opponents — `/` deliberately does not link/redirect to it; real deployments should gate it behind auth or a separate host. Domain types live in `src/lib/types.ts`; operator components in `src/components/operator/`.

Commands (run from `web/`): `npm install`, `npm run dev` (http://localhost:3000), `npm run build`, `npm run lint`. No test runner yet.

> **Env note:** in this WSL setup bare `node` is not on `PATH` — use the Windows `npm`/`npx` shims. The dev server (Windows Node) is reachable at `http://localhost:3000` from the Windows browser.

## Amnesia Labs plugins (`amnesia-labs-plugins/`)

A Claude Code **plugin marketplace** (`.claude-plugin/marketplace.json`, marketplace name `amnesia-labs`) containing one plugin, `brain`. Private alpha (`README.md`). Install:

```
/plugin marketplace add skitzo2000/amnesia-labs-plugins
/plugin install brain@amnesia-labs
```

### `brain` plugin (`amnesia-labs-plugins/brain/`)

Persistent, self-learning memory for Claude Code, backed by a hosted Brain service.

- **MCP server `b`** (`.mcp.json`, HTTP) at `${BRAIN_URL:-https://brain.amnesia-labs.com}/mcp`. Override `BRAIN_URL` for self-hosted. Tools: `r`=recall, `s`=store, `ss`=session, `p`=profile, `f`=feedback, `a`=admin, `rr`=research.
- **Core convention:** "Brain first, search second" — recall (`r`) before WebSearch/WebFetch/Glob/Grep/exploratory Bash; close the loop afterward with feedback (`f`) and store new lessons (`s`). Enforced by skills + hooks.
- **Skills** (`skills/`): `brain` (memory model, namespaces, vault rules, self-learning loop) and `research` (knowledge-driven dev loop: DISCOVER→RETRIEVE→APPLY→LEARN→EXPAND).
- **Commands** (`commands/`): `/brain-setup`, `/brain-update`, `/brainpack`, `/brainpack-skills`.
- **Hooks** (`hooks/hooks.json`): SessionStart loads a context brief; Stop auto-saves the session; PreToolUse injects "Brain first" prompts (WebSearch/WebFetch/Glob/Grep) and runs vault guards on Bash; PostToolUse redacts vault values from Bash output and nudges the feedback loop.

### Vault (secrets management)

The vault lets the agent *use* secrets without ever seeing their plaintext. Crypto is server-side: Brain encrypts/decrypts each value with the user's Keycloak `vault_dk`; MFA-fresh access (loa3, ~120s window) gates every value read. `r(namespace="<user>:vault")` returns a **catalog only** (episode_id / env_var / purpose) — never values.

- `bin/vault-unlock` — browser WebAuthn MFA → mints a loa3 JWT (OAuth auth-code + PKCE on a loopback redirect), cached in libsecret (`secret-tool`).
- `bin/vault-run <episode_id> [...] -- <cmd>` — resolves values, injects them as `$ENV_VAR` into the wrapped command's subprocess, and streams stdout/stderr through a redactor that masks the values. **The only path that touches plaintext.** Reference secrets as `$ENV_VAR` in the command, never as argv literals.
- `bin/vault-resolve`, `bin/get-brain-token.sh`, `bin/_vault_common.py` — shared OAuth discovery (RFC 9728 → 8414), PKCE token mint, libsecret JWT cache, and Brain REST client. Auth uses the shared public client `brain-plugin-client`.
- The PreToolUse Bash hook blocks inline `<<vault:...>>` placeholders so plaintext can't leak into command text.

When working in this plugin: it's Python (stdlib only) + bash + Markdown skill/command definitions; there is no build step or test suite. Changes to skills should be re-compressed via `/brainpack-skills`.

---

## Agent harness (`agent/`)

A **Python + FastAPI** red-team agent that drives a custom security tools MCP server via MCP and reasons with **Claude** (Anthropic SDK). The `web/` frontend calls it through Next.js rewrites at `/api/*`.

> Security context: this is offensive-security tooling intended for authorized testing only. Targets are organizer-owned and deliberately vulnerable. Never point the agent at systems outside the CTF scope.

### Architecture

- **`agent/main.py`** — FastAPI app. Accepts tasks (target URL + goal), runs an async Claude agentic loop that calls security tool MCP tools, and streams results back as SSE.
- **`tools/`** — Python MCP SSE server (`server.py`) wrapping five tools: `http_request`, `ffuf`, `nmap`, `sqlmap`, `nikto`. Base image `python:3.11-slim`; tools installed via apt + pip + ffuf binary download. MCP SSE endpoint: `http://tools:9876/sse`.
- **`docker-compose.yml`** — orchestrates five services on a shared `security-net` bridge:
  - `tools` — port 9876 (MCP SSE)
  - `agent` — port 8000 (FastAPI, uvicorn --reload)
  - `web` — port 3000 (Next.js, node:22-alpine)
  - `juice-shop` — port 3001 (deliberately vulnerable target)
  - `dvwa` — port 8081 (deliberately vulnerable target)

### API surface (`agent/main.py`)

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/tasks` | Start an agent task. Body: `{"target_url": "...", "goal": "..."}`. Returns `{"task_id": "..."}` (HTTP 202). |
| `GET` | `/tasks/{id}` | Poll task status. Returns `{task_id, status, result}` where status is `pending\|running\|done\|error`. |
| `GET` | `/tasks/{id}/stream` | SSE stream of agent events. Each event is `data: <json>\n\n`. Event types: `{"type":"reasoning","content":"..."}`, `{"type":"tool_call","id":"...","name":"...","input":{...}}`, `{"type":"tool_result","id":"...","content":"...","is_error":bool}` (paired to its call by `id`), `{"type":"done","status":"done\|error","result":...}`. |

The frontend operator console (`/agent`, `/activity`) connects to this stream via the Next.js `/api/*` rewrite.

### Agent loop

`run_agent` connects to the tools MCP SSE server, lists available tools, converts them to Anthropic tool format, then runs up to 10 Claude turns. Each turn: call `claude-sonnet-4-6` with the accumulated messages + security tools → push SSE events for text and tool-use blocks → execute tool calls against the MCP server → append results → repeat. Stops on `end_turn` or max turns.

### Commands

Run from the repo root:

```bash
# Start the full stack
docker compose up -d --build

# Tail agent logs
docker compose logs -f agent

# Stop everything
docker compose down
```

Set `ANTHROPIC_API_KEY` in your environment (or a `.env` file at the repo root) before starting. Never commit a filled-in `.env`.

### Runtime data directories

- `logs/` — per-run agent logs, one subdir per task: `logs/<task_id>/run.log` (human-readable timeline) and `logs/<task_id>/events.jsonl` (full structured stream events). Controlled by `LOGS_DIR` (default `/app/logs`, bind-mounted to repo-root `logs/`). The same events also go to stdout, so `docker compose logs agent` shows the live timeline.
- `results/` — scan/test output artifacts (`results/<task_id>/findings.jsonl`).
