# DeployIQ progress

Resume point for a new session. Update after every milestone.

## Environment (checked 2026-12-24)
- Python 3.12.3 (no ensurepip: venv made with `--without-pip` + get-pip.py, inside `.venv/`)
- Node 24.14, npm 11, git 2.43, Docker 29 (optional only), Google Chrome 159 at /usr/bin/google-chrome
- Playwright (Python) drives the system Chrome via `executable_path`; no browser download needed
- Something else already listens on `[::1]:5173`; DeployIQ binds `127.0.0.1` only. Use `http://127.0.0.1:5173`.
- Disk is tight (~5 GB free)

## Plan
1. Scaffold: repo, venv, FastAPI skeleton, SQLite models, React shell, `scripts/start.sh`
2. Shop template + simulator: real git repo, worktree deploys, real processes, health checks, traffic proxy on :9101/:9102, Vercel/Render/GitHub-shaped APIs, scenarios A-D, reset
3. Connectors + polling ingestion + timeline + SSE
4. Detection (failed deploys, browser error bursts, fingerprints)
5. Rules engine + evidence verification
6. Incident screen, approval, rollback, verification check
7. Fix PR (real branch/commit/tests), service map, compare
8. LLM engine (Anthropic Messages API over httpx) + stub tests
9. Real connectors (Vercel/Render/GitHub) with mocked HTTP tests
10. Ask, similar incidents, polish, screenshots
11. Clean-from-scratch run, docs, handover

## Status (update after each milestone)
- [x] M1 scaffold: `scripts/setup.sh`, `scripts/start.sh` (one command), stop, reset
- [x] M2 shop + simulator: real worktree deploys, health checks, traffic switching, failed deploy keeps old version, rollback
- [x] M3 connectors (sim reuses real Vercel/Render/GitHub parsing), polling ingestion, timeline, SSE
- [x] M4 detection: A, B, C open exactly one incident each, D none (e2e tests)
- [x] M5 rules engine + evidence verification (repeat runs: see MORNING.md)
- [x] M6 incident screen, approval dialog, rollback with verification check (Playwright test passes)
- [x] M7 fix PR (real branch/commit, tests run), service map, compare
- [x] M8 LLM engine (Anthropic SDK) with stub-model tests; labelled fallback to rules
- [x] M9 real connectors, mocked HTTP tests, writes refused unless ALLOW_REAL_ACTIONS=true
- [x] M10 Ask (fixed questions without a key), similar incidents tool, screenshots checked
- [x] M11 clean-from-scratch run, docs, handover (results in MORNING.md)

## How to resume
- Start: `scripts/start.sh` (UI http://127.0.0.1:5173). Tests: `.venv/bin/python -m pytest -q` (unit),
  `-m e2e` for end-to-end (starts its own stack on ports 9300/9311/9312/8100/5273).
- Repeat checks: `.venv/bin/python scripts/check_scenarios.py A B C D --runs 5`
- Code map: backend/deployiq (FastAPI app), simulator/sim (provider simulator), frontend/src (React), shop-template.
