# Architecture

```
                         ┌──────────────────────────── DeployIQ backend :8000 (FastAPI) ────────────────────────────┐
 Browser (shop page)     │                                                                                          │
  reporter.js ──POST────▶│ /api/intake/browser-errors ─▶ detection (fingerprint, burst of 3 in 60 s) ─┐            │
                         │                                                                            ▼            │
                         │  one asyncio task ─┬─ poll every 2 s ─▶ connectors ─▶ ingest (idempotent upsert) ─┐     │
                         │                    ├─ queued investigations ─▶ engine (LLM | rules) ─▶ verify ─▶ actions (proposed)
                         │                    └─ approved actions ─▶ rollback / fix PR / env redeploy ─▶ check ─▶ resolve
                         │                                                                                    │     │
                         │  SQLite/PostgreSQL: projects services service_links deployments error_events      │     │
                         │  incidents investigations investigation_steps evidence actions audit_log ◀────────┘     │
                         │  /api/events (SSE) ───────────────────────────────────────────────────────────────┐     │
                         └───────────────▲──────────────────────────────────────────────────────────────────┼─────┘
                                         │ ProviderConnector / SourceConnector (sim or real per provider)   │
             ┌───────────────────────────┴──────────────┐                                                   ▼
             │ Simulator :9000                          │                                     React UI :5173 (Vite proxy /api)
             │  /vercel/...  /render/v1/...  /github/...│
             │  deploy engine: git worktree → build →   │      real mode: api.vercel.com, api.render.com/v1, api.github.com
             │  start process (:92xx) → health check →  │
             │  switch proxy :9101 (web) / :9102 (API)  │
             │  runtime/shop-repo (real git history)    │
             │  generated traffic: headless Chrome      │
             └──────────────────────────────────────────┘
```

## Pieces

- **Simulator** (`simulator/sim`). A small deployment platform. Commits on `main` are picked up per root
  directory (`web/` → "Vercel", `api/` → "Render"). Each deploy checks the commit out into a git worktree, builds
  it, starts a real process, captures stdout/stderr, runs a health check and only then switches the public
  proxy. It serves provider-shaped REST APIs with different JSON shapes and status names, a GitHub-shaped API
  backed by the real repo (commits, compare, contents, branches, PRs, check runs that really run the tests), and
  headless-Chrome traffic labelled `traffic=generated`.
- **Connectors** (`backend/deployiq/connectors`). `ProviderConnector` (services, deployments, logs, env var names,
  rollback, health) and `SourceConnector` (commits, diff, file at commit, pull request). Real Vercel, Render and
  GitHub implementations share one HTTP client with timeouts, retries on 429/5xx with backoff, and clear 401/403
  errors. Simulator connectors subclass them, so the same parsing and normalisation run in the demo. Writes in
  real mode are refused unless `ALLOW_REAL_ACTIONS=true`. Env var values are dropped inside the connectors.
- **Ingestion and detection.** Polling (no webhooks), upserts keyed by provider and deployment ID, redacted raw
  payload stored per deployment. An incident opens on a failed deployment or on 3 similar browser errors within
  60 s, grouped by fingerprint (service, normalised message, top frame function and file).
- **Investigation.** Nine read-only tools; every call is stored as a step and streamed live. The rules engine
  reads the failing source line, extracts the missing property, follows the page's API calls through service
  links, and scores every recent deployment by its diff. The LLM engine (Anthropic, bounded steps, tokens and
  time) uses the same tools and returns the same schema. `verify.py` checks every quote and reference against
  stored data, drops what does not match, and downgrades `confirmed` unless two verified supporting items of
  different types (one a diff, log or config item) back it.
- **Actions.** Proposed by DeployIQ's code from the result (targets computed from stored deployments, not model
  text). Approval is bound to a hash of the exact target and is a conditional state change, so it runs once.
  Rollback also pauses Render auto-deploy. Fix PRs are real branches, commits and test runs; never merged.
  An incident is resolved only after a verification check passes.
- **UI.** React + Tailwind, live via SSE with polling fallback. Overview, Timeline (swimlanes with incident bands),
  Deployment (logs with search, diff vs previous good), Incident, Service map (React Flow), Ask, Connections, Demo.
