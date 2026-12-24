# What I need from you

Nothing here blocks the demo: everything runs against the local simulator. These are needed to point
DeployIQ at real accounts. Put values in `.env` (never commit it). After editing `.env`, restart with
`scripts/stop.sh && scripts/start.sh`, open **Connections** and click **Test connections**.

Writes to real providers stay off until you also set `ALLOW_REAL_ACTIONS=true`. With it off, DeployIQ
still reads, investigates and proposes, but an approved rollback or PR fails with
"ALLOW_REAL_ACTIONS is false" and nothing is sent.

## 1. Vercel token

- **Why:** list projects and deployments, read build logs, read env var names, and (if allowed) instant rollback.
- **Where:** vercel.com → Account Settings → Tokens → Create. Scope it to the team that owns the web project.
- **Least access:** a token scoped to that one team. Vercel tokens are not read-only, so keep
  `ALLOW_REAL_ACTIONS=false` until you want rollbacks. Set an expiry.
- **`.env`:**
  ```
  VERCEL_MODE=real
  VERCEL_TOKEN=...
  VERCEL_TEAM_ID=team_...          # only for team projects
  VERCEL_PROJECT_IDS=prj_...       # optional; empty = every project the token can see
  ```
- **Test:** Connections → Test connections shows Vercel "ok"; Timeline shows your Vercel deployments within a few seconds.
- **Notes:** endpoints used: `GET /v9/projects`, `GET /v9/projects/{id}`, `GET /v6/deployments?projectId&limit&until`,
  `GET /v3/deployments/{id}/events?builds=1`, `GET /v9/projects/{id}/env`, `POST /v1/projects/{id}/rollback/{deploymentId}`.
  Checked against docs found by web search on 2026-12-24; **unverified details**: Vercel's reference lists both
  `/v6` and `/v7` for listing deployments (I used `/v6`), and instant rollback may return 402 on the Hobby plan.
  Production deployment is detected from `targets.production.id` on the project.

## 2. Render API key and owner ID

- **Why:** list services and deploys, read logs, read env var **names**, roll back, pause auto-deploy.
- **Where:** dashboard.render.com → Account Settings → API Keys. Owner (workspace) ID: the `ownerId` on any
  service, or Workspace Settings (looks like `tea-...` or `usr-...`).
- **Least access:** Render API keys are account-wide; there is no read-only key. Keep `ALLOW_REAL_ACTIONS=false`
  until you want DeployIQ to roll back. Revoke the key after testing.
- **`.env`:**
  ```
  RENDER_MODE=real
  RENDER_API_KEY=rnd_...
  RENDER_OWNER_ID=tea-...
  RENDER_SERVICE_IDS=srv-...       # optional; empty = all services in the workspace
  ```
- **Test:** Test connections shows Render "ok"; open a Render deployment in DeployIQ and its Logs tab loads.
- **Notes:** Render's env var API returns values. The connector drops them before anything is stored, logged or
  sent to a model (unit test: `test_render_env_values_never_leave_connector`). A Render rollback leaves auto-deploy
  on, so DeployIQ also sends `PATCH /v1/services/{id} {"autoDeploy":"no"}`; the approval dialog says so.
  Logs come from `GET /v1/logs?ownerId&resource&startTime&endTime` (time-window pagination via `hasMore`,
  `nextStartTime`, `nextEndTime`). **Unverified:** the exact PATCH body for `autoDeploy` (taken from the API
  reference's service object; not confirmed by a live call).

## 3. GitHub token

- **Why:** read commits, diffs and files for investigations; with approval, create a branch, one commit and a PR.
- **Where:** github.com → Settings → Developer settings → Fine-grained tokens.
- **Least access:** fine-grained token for the one repository. Read-only use: *Contents: Read*, *Metadata: Read*,
  *Checks: Read*. To open fix PRs add *Contents: Read and write* and *Pull requests: Read and write*.
- **`.env`:**
  ```
  GITHUB_MODE=real
  GITHUB_TOKEN=github_pat_...
  GITHUB_REPO=owner/repo
  ```
- **Test:** Test connections shows GitHub "ok"; a deployment's "Diff vs previous good" tab loads.
- **Notes:** headers `Accept: application/vnd.github+json`, `X-GitHub-Api-Version: 2022-11-28`. Fix PRs are never merged.

## 4. Service links and monorepo layout

- **Why:** DeployIQ learns which service calls which from browser reports, but a config line makes the map
  right before any traffic. Service IDs are slugs of the provider service names.
- **`.env`:** `SERVICE_LINKS=my-web->my-api` (comma-separated pairs).
- **Also needed for real projects:** the browser reporter. Copy `shop-template/web/reporter.js` into your
  frontend and set `window.SHOP_CONFIG = {deployiqUrl, release, service}` (release = the deployed commit SHA,
  e.g. from `VERCEL_GIT_COMMIT_SHA` at build time). Add your site's origin to `EXTRA_CORS_ORIGINS`.
  Note: a real deployment of DeployIQ would need to be reachable from browsers; this POC binds to 127.0.0.1 only.

## 5. A verification check for real mode

- **Why:** incidents close only after a check passes. In sim mode the check is real headless-browser checkouts.
  For real providers there is only a minimal hook.
- **`.env`:** `CHECK_URL=https://your-site/some-page` — DeployIQ GETs it 3 times and needs 2xx each time. That is
  much weaker than the simulator's browser checkout: it would not have caught scenario A. Without `CHECK_URL`,
  real-mode incidents stay open after a fix ("no check configured"). Decide what a good synthetic check is for your app.

## 6. LLM key

- **Why:** the LLM engine investigates with the same read-only tools and handles free-form Ask questions.
  Without a key the rules engine is used and the UI says so.
- **Where:** console.anthropic.com → API Keys.
- **Least access:** a key in a workspace with a spend limit.
- **`.env`:**
  ```
  LLM_API_KEY=sk-ant-...
  LLM_MODEL=claude-opus-5-5        # default; any current Claude model ID works
  LLM_MAX_STEPS=12
  LLM_MAX_TOKENS=2000
  LLM_TIMEOUT_S=90
  ```
- **Test:** Connections shows "LLM configured"; run scenario A; the incident's Cause card shows `engine: llm`.
  If the call fails the card shows `engine: rules (fallback)` with the reason.
- **Notes:** only tested with a stubbed model (no key available tonight). The request uses the server-side
  refusal fallback (`fallbacks: "default"`, beta `server-side-fallback-2026-07-01`); if your account rejects it,
  the investigation falls back to rules and the reason is shown.

## 7. Decisions for you

- Should a Render rollback be allowed to pause auto-deploy automatically, or only suggest it? (Currently: it pauses, and says so.)
- What counts as "resolved" in real mode (see 5)?
- PostgreSQL: `docker-compose.yml` is provided but was not run (disk nearly full). Run `docker compose up -d`,
  `pip install "psycopg[binary]"`, set `DATABASE_URL` and run the tests to confirm.
