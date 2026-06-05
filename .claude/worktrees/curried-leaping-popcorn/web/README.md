# CTF frontend (`web/`)

Next.js + TypeScript frontend for the authorized, isolated attack/defense CTF.
Built with the App Router, Tailwind v4, and shadcn/ui. **Frontend-only scaffold**
for now — everything runs on mock data; there is no backend yet.

## Two roles, one app

The app has two intentionally separated surfaces (Next.js route groups):

- **Target surface** — `src/app/(target)/`, served at `/`. The public-facing
  defended service the *opposing* team attacks to capture our flag. Currently a
  placeholder; the real attack surface, auth, and flag come later.
- **Operator console** — `src/app/(operator)/`, served at `/console`, `/agent`,
  `/activity`, `/findings`. Control & observability for *our* red-team agent
  harness: start/stop the agent, watch its reasoning loop and security tool MCP
  calls, and review findings/captured flags.

> **Security note:** the operator console must **not** be reachable by the
> opposing team. It is kept on its own routes here for convenience, but in a real
> deployment it should live behind authentication and/or on a separate host from
> the target surface. `/` deliberately does **not** link to or redirect to the
> console.

## Getting started

```bash
npm install      # if dependencies aren't installed yet
npm run dev      # dev server at http://localhost:3000
npm run build    # production build (also type-checks)
npm run lint     # eslint
```

Then open:

- `http://localhost:3000/` — target surface (placeholder)
- `http://localhost:3000/console` — operator console

> **Environment note:** in this WSL setup, bare `node` is not on `PATH`; use the
> `npm`/`npx` shims (the Windows Node install) for all commands.

## Layout

```
src/
  app/
    (operator)/        # private operator console (forced dark theme)
      console/ agent/ activity/ findings/
    (target)/          # public defended service (served at /)
    layout.tsx         # root layout (fonts, metadata)
    globals.css        # Tailwind v4 + shadcn theme tokens
  components/
    ui/                # shadcn/ui primitives
    operator/          # console components (control panel, feed, findings…)
    nav/               # operator sidebar
  lib/
    types.ts           # domain types
    mock-data.ts       # sample data backing the UI
```

## Not yet built

Real backend/API, live agent + MCP tool wiring, real-time streaming, the actual
flag + defended attack surface, operator auth, and Docker packaging.
