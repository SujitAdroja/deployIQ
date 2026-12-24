# Good morning: read this first

## Start the demo

```bash
cd ~/Documents/DeploymentIQ
scripts/start.sh            # about 20 s; then open http://127.0.0.1:5173  (127.0.0.1, not localhost)
```

Then **Demo controls → Run A** and open the incident from Overview. The 4-minute script with spoken lines is
`docs/DEMO_SCRIPT.md`. Stop with `scripts/stop.sh`, return to healthy with `scripts/reset.sh`.
Everything is stopped right now, and the last reset left the shop healthy.

## What works (I ran each of these)

- **The main demo, end to end, in the UI.** The shop is healthy; scenario A renames `total` → `total_amount` while
  a harmless footer change deploys at the same time. Both "providers" say live/ready, and checkout breaks in a real
  headless Chrome. DeployIQ opens one incident from the browser errors, confirms the API commit as the cause with
  verified evidence, rules out the footer deploy with a reason, proposes a rollback and a fix PR. Approving the rollback
  rolls Render back, pauses auto-deploy, runs real browser checkouts and closes the incident only when they pass.
- **Scenario B:** the API deploy fails its health check (`KeyError: 'TAX_SERVICE_URL'`), the old version keeps serving,
  and the incident says "blocked release, not an outage". Cause confirmed by log, config and diff evidence. The action never
  invents a value: approving it before the variable exists fails and re-proposes. After you set the variable (Demo controls
  form), it redeploys, checks and resolves.
- **Scenario C:** cause is the web commit (`order.items.length`). **Scenario D:** no incident.
- **Fix PR:** a real branch and commit in the sample repo that returns `total` next to `total_amount`; the repo's tests
  run on the branch (4 passed); never merged.
- **Rules engine** reasons from the stack trace, the failing source line, the page's API calls and the diffs. It never
  sees scenario IDs. **Evidence checks:** every quote and reference is checked against stored data; false ones are
  dropped and `confirmed` is downgraded.
- **LLM engine** (Anthropic SDK, default `claude-opus-5-5`), bounded steps, tokens and time, with a labelled rules fallback.
  **Tested only with a stubbed model**, because no key was available.
- **Real Vercel, Render and GitHub connectors** are tested with mocked HTTP only. Write actions are refused while
  `ALLOW_REAL_ACTIONS=false`.
- **All 9 screens** were checked in Chrome at 1366×768, in light and dark themes: `docs/screenshots/` (`dark-*` for
  dark, `demo-1..4` from the Playwright test). The light-theme capture logged no browser console errors.

## What is simulated

Vercel, Render and GitHub are all simulated by default (the UI shows a "Simulated providers" label). The simulation
is real underneath: git commits, worktree checkouts, real processes on local ports, real health checks, a real reverse
proxy switching traffic, and real headless-Chrome traffic (labelled `traffic=generated`). What is not real: the
provider accounts and APIs (the simulator mimics their JSON shapes), the "build" (a compile check or a file copy, no
`pip install`), and the Render dashboard (a small form on Demo controls stands in for it).

## Test results I actually saw

| Run | Result |
|---|---|
| Unit tests (`pytest -m "not e2e"`), final code | **55 passed** |
| Full suite (unit + e2e + Playwright UI) after a clean `git clean -xdf` + `scripts/setup.sh` | run 1: **10 failed, 50 passed**; runs 2, 3 and final: **60 passed** |
| `check_scenarios.py A B C D --runs 5` (before the clean setup) | **A 5/5, B 5/5, C 5/5, D 5/5** |
| Scenario A three times in a row with approve + recovery, after the clean setup | **3/3 passed** (all confirmed, decoy ruled out, resolved) |

About the 10 failures in the first full run: they were all unit tests that run after the ~3-minute e2e tests, and the
output was not captured. I could not reproduce them in three further full runs. The most likely cause was the test
fixtures fixing their reference time at import, so they aged during the slow e2e tests; I made that time per test. If you
see it again: `.venv/bin/python -m pytest -q -m "not e2e"` runs the unit tests alone (always passed).

## Known problems and limits

- **Not tested with real accounts or a real LLM.** See `NEEDS_FROM_ME.md` for keys, least access and how to test each.
  Some API details are marked unverified there (Vercel `/v6` vs `/v7` deployment listing; Render `autoDeploy` PATCH body).
- **Real-mode verification is weak:** without the simulator, "resolved" needs `CHECK_URL` (three GETs must return 2xx).
  That would not have caught scenario A. A proper synthetic checkout for your app is a decision for you.
- **PostgreSQL** support is via SQLAlchemy and `docker-compose.yml` but was **not run** (disk is 98 % full, ~3.8 GB free).
- **Speed:** generated traffic takes ~35 s in scenario A because each failing browser session waits 4 s for a total
  that never renders. The incident usually opens 10-15 s after the deploys finish.
- Something else on this machine listens on `[::1]:5173`, so use `http://127.0.0.1:5173`, not `localhost:5173`.
- The service map's repository node draws its "deploys" edges from its right-hand side, which looks a little odd.
- Render log fetching uses a time window (as Render's API does), so a deployment's logs can include the last lines of the
  previous instance shutting down.
- One background asyncio task with thread workers; fine for one user, not built for load.

## Future work (left out on purpose)

Cost tracking, security scanning, deployment readiness checks, AWS, billing, teams and sign-in. Also: webhooks
(paid plans), a real synthetic checkout for real mode, alerting (Slack/e-mail), and LLM-written fix patches.

## Where things are

`README.md` (setup, start, stop, reset), `NEEDS_FROM_ME.md`, `DECISIONS.md`, `PROGRESS.md`, `docs/ARCHITECTURE.md`,
`docs/DEMO_SCRIPT.md`, `docs/screenshots/`. Logs: `runtime/logs/`. Git: local commits only, nothing pushed.
