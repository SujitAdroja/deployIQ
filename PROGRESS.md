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

## Status
- [ ] M1 ... (updated below as work lands)
