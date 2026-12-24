# DeployIQ (proof of concept)

Each platform can explain its own failures. DeployIQ explains the failures that happen between them.

DeployIQ puts every deployment from Vercel, Render and GitHub on one timeline, notices when something breaks
(failed deploys, bursts of browser errors), finds the cause across providers with verified evidence, and applies
a fix (rollback, fix PR, missing variable) only after a person approves it.

**Out of the box everything runs against a local simulator**: real git commits, real worktree deploys, real
processes, real health checks and real headless-browser traffic, but no cloud accounts. The UI shows a
"Simulated providers" label whenever any provider is in simulator mode. See `NEEDS_FROM_ME.md` to connect real accounts.

## Requirements

- Linux or macOS, Python 3.11+, Node.js 18+, git
- Google Chrome or Chromium (for generated traffic and the Playwright test). Set `CHROME_PATH` in `.env` if it is not on `PATH`.
- Free ports on 127.0.0.1: 5173 (UI), 8000 (API), 9000 (simulator), 9101/9102 (shop), 9200-9299 (deploy instances).
  All are configurable in `.env`. Nothing is ever killed to free a port.

## Set up (once)

```bash
cd DeploymentIQ
scripts/setup.sh
```

This creates `.venv/`, installs Python packages, installs `frontend/node_modules`, and copies `.env.example` to `.env`.
It installs nothing outside this folder.

## Start, stop, reset

```bash
scripts/start.sh      # simulator, backend, frontend in the background; logs in runtime/logs/
scripts/stop.sh       # stops only what start.sh started
scripts/reset.sh      # back to a healthy shop and an empty DeployIQ; safe to run repeatedly
```

Then open **http://127.0.0.1:5173** (use `127.0.0.1`, not `localhost`).
The first start builds the sample repo and deploys it, which takes about 15 seconds.

## Run the demo

In the UI: **Demo controls → Run A**, then open the incident from Overview. Or from a terminal:

```bash
scripts/scenario.sh A     # A, B, C or D
```

| Scenario | What happens | Expected |
|---|---|---|
| A | API renames `total` to `total_amount`; a harmless web deploy lands at the same time | Both deploys green, checkout broken; cause is the API commit; decoy ruled out |
| B | API commit needs `TAX_SERVICE_URL`, which is not set | API deploy fails, old version keeps serving; "blocked release, not an outage" |
| C | Web commit reads `order.items.length` | Cause is the web commit |
| D | Harmless API copy change | No incident |

The 4-minute script with spoken lines is in `docs/DEMO_SCRIPT.md`.

## Tests

```bash
.venv/bin/python -m pytest -q -m "not e2e"     # unit tests, ~3 s, no servers needed
.venv/bin/python -m pytest -q -m e2e           # starts its own stack on ports 9300/9311/9312/8100/5273, ~5 min
.venv/bin/python scripts/check_scenarios.py A B C D --runs 5    # repeat checks against the running stack
```

The e2e tests include the Playwright demo test (`backend/tests/test_e2e_ui.py`): healthy → scenario A → incident
confirmed → approve rollback → resolved after a passing browser check. It saves screenshots to `docs/screenshots/demo-*.png`.

## Layout

```
backend/        FastAPI app (deployiq/), tests/            :8000
frontend/       React + TypeScript + Vite + Tailwind        :5173
simulator/      provider simulator (sim/)                   :9000, shop :9101 web / :9102 API
shop-template/  source of the sample shop
runtime/        generated repo, worktrees, databases, logs (gitignored)
scripts/        setup, start, stop, reset, scenario, checks, screenshots
docs/           ARCHITECTURE.md, DEMO_SCRIPT.md, screenshots/
```

## Configuration

All settings live in `.env` (see `.env.example`). Highlights:

- `VERCEL_MODE`, `RENDER_MODE`, `GITHUB_MODE`: `sim` (default) or `real`, per provider.
- `ALLOW_REAL_ACTIONS=false` (default): real providers are read-only; approved actions against them are refused.
- `LLM_API_KEY`: optional. Without it the rules engine investigates; with it the LLM engine does, and the rules
  engine is a labelled fallback.
- `DATABASE_URL`: SQLite in `runtime/` by default; PostgreSQL works through SQLAlchemy (`docker-compose.yml`, untested tonight).

## Security notes

- Every server binds to 127.0.0.1. CORS allows only the UI origin and the shop origin.
- Secrets in logs, payloads, diffs and error text are redacted before storage and before any model call.
  Environment variable values are dropped inside the connectors; only names are kept.
- Logs, diffs, commit messages and error text are treated as untrusted data. The investigator has read-only tools;
  actions are computed by DeployIQ's code and run only after approval.
- Keys are read from `.env` only and never shown in the UI.
