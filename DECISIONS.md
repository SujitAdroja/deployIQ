# Decisions

One or two lines each, in roughly the order they were made.

1. **venv without ensurepip.** This machine lacks `python3-venv` and there is no sudo, so `scripts/setup.sh` falls back to `venv --without-pip` plus `get-pip.py`, all inside the project.
2. **System Chrome for browsers.** Playwright drives `/usr/bin/google-chrome` via `executable_path` (or `CHROME_PATH`) instead of downloading browsers into `~/.cache`.
3. **127.0.0.1 everywhere.** Another process already listens on `[::1]:5173`, so all servers bind `127.0.0.1` and docs use `http://127.0.0.1:5173`, never `localhost`.
4. **Simulator serves provider-shaped APIs.** The simulator exposes Vercel-, Render- and GitHub-style REST endpoints. The "sim" connectors are thin subclasses of the real connectors (different base URL, dummy token, writes always allowed), so normalisation and pagination code is exercised for real.
5. **Real deploys in the simulator.** Each deploy is a `git worktree` + a real process on a private port (9200+), a health check, then the public proxy port switches. Failed health check = deploy failed, old version keeps serving.
6. **Auto-deploy by watching `main`.** Scenarios only make ordinary commits; the simulator notices new commits under each service's root dir and deploys, like Git-connected providers do.
7. **Vercel status mapping.** Vercel reports READY for both current and old deployments; `READY` is mapped to `live` only for the project's current production target, otherwise `superseded`.
8. **Unknown provider statuses** normalise to `building` (keep polling, open no incident) and the raw status is stored and shown.
9. **Logs on demand.** Logs are fetched only when an investigation or a person asks, then redacted and cached on the deployment row. Render logs are fetched by time window (that is how Render's API works).
10. **Evidence is checked against stored observations.** A quote must appear in the stored logs, the canonical deployment text, the incident's error events, the config names seen by a tool, or a diff a tool actually fetched. Unmatched items are dropped and shown as dropped.
11. **Monorepo-aware comparisons.** Comparing two deployments only shows files under that service's root directory; other services' changes are counted as hidden. Without this the decoy web deploy's diff included the API rename.
12. **Fix generation is derived from the diff,** never from scenario knowledge: `restore_field` (a removed key reappears under a new name with the same value) or `revert_file_change` (put back the lines a commit replaced).
13. **Missing variables are never guessed.** The `set_env_var` action, once approved, only checks the variable name now exists, redeploys and verifies. If it is still missing the action fails and a fresh copy is proposed.
14. **Approval = conditional UPDATE** (`proposed` → `approved` where target hash matches). The worker claims `approved` → `running` the same way, so double approvals and double workers run once.
15. **Incident closes only after a real check.** In sim mode the check is headless-Chrome checkouts against the shop (labelled generated traffic). In real mode `CHECK_URL` is the minimal check; see NEEDS_FROM_ME.md.
16. **Health that users see** counts browser errors from the last 2 minutes that are not part of a resolved incident. Provider status is shown beside it, never merged into it.
17. **One background task.** A single asyncio loop polls providers every 2 s and dispatches queued investigations and approved actions to threads; SSE pushes changes to the UI.
18. **LLM provider: Anthropic Messages API via the official SDK,** default model `claude-opus-5-5` (current default per the Claude API reference), adaptive thinking (model default), `fallbacks: "default"` (server-side refusal fallback, beta `server-side-fallback-2026-07-01`), answers via a `submit_result` tool validated by Pydantic. Bounded by `LLM_MAX_STEPS`, `LLM_MAX_TOKENS`, `LLM_TIMEOUT_S`.
19. **Rules engine stays the fallback,** labelled `rules (fallback)` with the reason, when the LLM call fails, refuses, runs out of steps or returns invalid output three times.
20. **Ask without a key** answers four fixed questions with the same tools and says so; anything else returns the list of supported questions.
21. **Demo env-var form** stands in for Render's dashboard in scenario B. The value goes straight to the simulator; DeployIQ never stores it.
22. **Vercel API versions:** `/v9/projects`, `/v6/deployments` (docs list both v6 and v7 for listing), `/v3/deployments/{id}/events`, rollback `POST /v1/projects/{id}/rollback/{deploymentId}` (documented; the `/v9` path is only used by the CLI).
23. **No PostgreSQL run.** The code is PostgreSQL-compatible through SQLAlchemy and `DATABASE_URL`; `docker-compose.yml` provides one. It was not run tonight (disk was nearly full; no image pulled).
