<!-- BEGIN:nextjs-agent-rules -->
# This is NOT the Next.js you know

This version has breaking changes — APIs, conventions, and file structure may all differ from your training data. Read the relevant guide in `node_modules/next/dist/docs/` before writing any code. Heed deprecation notices.
<!-- END:nextjs-agent-rules -->

## Backend integration

`next.config.ts` rewrites `/api/:path*` → `${AGENT_URL}/:path*` (defaults to `http://localhost:8000`). In Docker Compose, `AGENT_URL=http://agent:8000` is injected automatically.

All views currently run on mock data from `src/lib/mock-data.ts`. When wiring real data:
- Operator console pages (`/console`, `/agent`, `/activity`, `/findings`) should call `/api/tasks` and consume the `/api/tasks/{id}/stream` SSE endpoint.
- SSE events from the agent are `{"type":"reasoning"|"tool_call"|"tool_result"|"done", ...}`. `tool_call` and `tool_result` share an `id`; `task-context.tsx` pairs the result onto the matching `ToolCall` so the feed shows each call with its output. Map these to the activity feed types in `src/lib/types.ts`.
