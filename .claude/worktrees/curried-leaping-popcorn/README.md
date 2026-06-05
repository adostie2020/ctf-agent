# CTF Attack/Defense Platform

An authorized, isolated attack/defense CTF platform. An LLM agent — equipped with security tooling via MCP — finds and exploits vulnerabilities in target services to capture flags.

## Monorepo layout

```
agent/          FastAPI harness: Claude + security tools MCP agentic loop
tools/          MCP SSE server wrapping nmap, sqlmap, ffuf, nikto, httpx
web/            Next.js 16 operator console + CTF target frontend
amnesia-labs-plugins/  brain plugin (persistent agent memory)
docker-compose.yml     Orchestrates all services
logs/           Agent run logs
results/        Scan output artifacts
```

## Services

| Service | Port | Description |
|---------|------|-------------|
| `tools` | 9876 (MCP SSE) | Python MCP server: nmap, sqlmap, ffuf, nikto, http_request |
| `agent` | 8000 | FastAPI harness (Claude → tools MCP loop) |
| `web` | 3000 | Next.js frontend (operator console + target surface) |
| `juice-shop` | 3001 | OWASP Juice Shop (deliberately vulnerable target) |
| `dvwa` | 8081 | DVWA (deliberately vulnerable target) |

## Quick start

```bash
# Copy and fill in your API key
cp .env.example .env   # set ANTHROPIC_API_KEY

# Build and start everything
docker compose up -d --build

# Tail agent logs
docker compose logs -f agent
```

## Agent API

The FastAPI agent (`agent/main.py`) exposes three endpoints, proxied through the Next.js frontend at `/api/*`:

- `POST /api/tasks` — start an agent task `{"target_url": "...", "goal": "..."}`
- `GET /api/tasks/{id}` — poll status (`pending|running|done|error`)
- `GET /api/tasks/{id}/stream` — SSE stream of reasoning steps and tool calls

## Scope

Targets are organizer-owned and deliberately vulnerable. The agent must never be pointed at systems outside the CTF scope.
