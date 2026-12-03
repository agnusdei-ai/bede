# Working on the Bede codebase

This is for people editing the code itself — parents setting up Bede for
their family want `docs/PRODUCTION_SETUP.md` instead; the public demo has
its own `docs/DEMO_HOSTING.md`.

## Project layout

```
homeschool-api/      FastAPI backend — the real production API
homeschool-tutor/    Production React frontend (Vite + TypeScript + Tailwind)
demo/                Lighter public demo frontend — see demo/README.md
docs/                All documentation (this file, setup guides, etc.)
```

`CLAUDE.md` at the repo root has the full architecture deep-dive (request
flow, the AI service's prompt structure, the frontend's streaming state
machine, etc.) — read that first if you're orienting yourself in the
codebase, this page just covers running things locally.

## Frontend (`homeschool-tutor/`)

Vite + React + TypeScript + Tailwind, no test runner configured:

```bash
cd homeschool-tutor
npm install
npm run dev         # http://localhost:5173 with HMR
npm run build       # tsc + vite build — type errors fail the build
npx tsc --noEmit    # type-check without building
```

### One build for every screen (adaptive layout)

The app and the setup wizard are one build that adapts to the space it has:
a phone either way up, a tablet, a laptop or a desktop. Layout uses
Tailwind's width breakpoints (`sm`/`md`/`lg`), the `short:` screen (a phone
held sideways, under 500px tall), the `touch:` screen (`any-pointer: coarse`:
compact controls grow to a 44px target on a touch screen, so a desktop page
stays dense) and rem units, so the in-app text size (87.5-200%) and the
browser's own text size both apply. There is no user-agent check and no
separate mobile build. Setting rows that hold a label and a control use
`flex-wrap`, so at large text on a phone the control moves under its label
instead of off the side of the screen.

jsdom does no layout, so the rendering is measured in real Chromium by hand:

```bash
(cd homeschool-tutor && npx vite --port 5301 --host 127.0.0.1)
APP_URL=http://127.0.0.1:5301 node scripts/adaptive_layout_check.cjs
```

It checks the wizard's pages (rendered by `wizard.py` itself) and the main app
screens with every API mocked, at 360x740 to 2560x1440 (phones both ways up,
tablets, laptops, desktops), at 100/150/200% in-app text and at 200% browser
zoom on a 1366x768 laptop. It fails on the page scrolling sideways, a control
outside the screen that nothing scrolls to, a control covered by another, or a
dialog taller than the screen that does not scroll; small tap targets, clipped
text and over-long lines are listed for review. `ONLY=wizard`, `SCREENS=`,
`VPS=`, `SCALES=` and `OUT=report.json` narrow or record a run. The classes
that make it work are pinned by `src/adaptiveLayout.test.tsx` and
`scripts/setup_wizard/test_wizard.py`.

### Native iOS wrapper security updates

After updating `@capacitor/ios`, run `npm run build` and `npm run cap:sync`
from `homeschool-tutor/`. Commit the regenerated
`ios/App/CapApp-SPM/Package.swift` alongside the npm manifest and lockfile:
the native app uses that Swift package pin, not the npm lockfile alone.
Then run `npm run cap:open` on macOS, rebuild in Xcode, and redistribute the
app to every device. Updating the web deployment does not patch an installed
native wrapper. Version 8.4.3 fixes GHSA-rvm3-566m-v7fv; disabling
`CapacitorHttp` alone is not a mitigation on affected versions.

## Backend (`homeschool-api/`)

FastAPI with async SQLAlchemy — requires a live PostgreSQL connection on
startup (it runs `CREATE TABLE IF NOT EXISTS` and initializes encryption key
material from the DB; there's no in-memory fallback):

```bash
cd homeschool-api
pip install -r requirements.in   # or requirements-dev.in for tests too
cp .env.example .env   # then fill in values, including a real DATABASE_URL
uvicorn main:app --reload --port 8000
# API docs at http://localhost:8000/docs (only when DISABLE_API_DOCS=false)
```

## Demo (`demo/`)

Both demo tiers are backend-mediated — point it at a local backend with
`DEMO_PIN` set:

```bash
cd demo
npm install
VITE_DEMO_API_BASE=http://localhost:8000 npm run dev
```

See `demo/README.md` for what's different from production, and
`docs/DEMO_HOSTING.md` for deploying the demo's own backend.

## Full stack via Docker

If you want to run the whole production stack locally (Caddy + nginx +
FastAPI + Postgres) rather than the pieces individually above, see
`docs/PRODUCTION_SETUP.md` — `make setup` works the same way for local
development as it does for a real deployment.
