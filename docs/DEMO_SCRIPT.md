# Demo script (about 4 minutes)

Screen: 1366 × 768, browser at 100 %. Light theme reads best on projectors.

## Before you go on stage (5 minutes earlier)

1. `scripts/start.sh` (or check it is running: http://127.0.0.1:5173).
2. Demo controls → **Reset everything**. Wait for "Reset complete" and both services "serving".
3. Click **Send 3 checkouts** once: it should say "3 checkouts succeeded". This warms up Chrome.
4. Open tabs: (1) DeployIQ Overview, (2) the shop http://127.0.0.1:9101.

## Script

| Time | Click | Say |
|---|---|---|
| 0:00 | Overview tab | "This is a small shop: the web front end runs on Vercel, the API on Render, code on GitHub. Here, both providers are simulated locally, with real deploys and real processes. DeployIQ puts every deployment on one timeline and watches what users actually get." |
| 0:20 | Shop tab: add two items, **Check out** | "Checkout works. Order total, done." |
| 0:35 | DeployIQ → **Demo controls** → **Run A** | "Now two ordinary changes land within seconds. A backend commit renames a response field, and someone updates the footer on the web side." |
| 0:50 | Point at *Current scenario* steps | "Both deploys go green. Render says live. Vercel says ready." |
| 1:05 | Shop tab: reload, add item, **Check out** | "But checkout is broken. Nothing renders. Each provider is right about itself, and the shop is still down." |
| 1:20 | **Overview** | "DeployIQ saw the browser errors from the shop. Three similar errors within a minute opened one incident, and it started investigating on its own." |
| 1:35 | Click the incident | "Provider status on the left says live and ready; what users get says errors. That gap is the point." |
| 1:50 | Point at **Investigation steps** | "These are the read-only steps it took: it read the line in the stack trace, saw the page reads `order.total`, followed the page's API calls to the Render service, and compared every recent deployment with the one before it." |
| 2:10 | Point at **Cause** (Confirmed) | "The cause is the API deploy that renamed `total` to `total_amount`. It is marked confirmed only because DeployIQ checked each quote against stored data: the error, and the exact diff lines." |
| 2:25 | Scroll to **Evidence** → click **Open diff line** on `"total": round(total, 2)` | "Every piece of evidence opens the exact line." Back with the browser back button. |
| 2:40 | Point at **Ruled out** | "The footer change deployed at the same moment. It is ruled out with a reason: it never touched the code that fails." |
| 2:50 | **Review and approve** on the rollback | "It proposes a rollback and a fix PR. Nothing runs without me. The dialog says which service, which version now, which version after, and the side effect: Render leaves auto-deploy on after a rollback, so DeployIQ pauses it." |
| 3:10 | **Approve rollback** | "One approval, one exact action. Now it rolls back, waits for the old version to be live, and runs real checkouts in a browser before it closes anything." |
| 3:30 | Wait for green **Resolved** | "Three of three checkouts passed, so the incident is resolved." |
| 3:40 | **Review and approve** the PR → **Approve and open PR** (optional if time) | "The fix PR keeps the old field next to the new one, and the repo's tests run on the branch. It is never merged automatically." |
| 3:50 | **Timeline** | "And here it is on one timeline: both deploys, the incident band, the ring on the cause, and the rollback." |

## If something fails on stage

- **No incident after Run A (30 s):** go to Demo controls → *Generated traffic* → **Send 3 checkouts**. Three failed
  checkouts are enough to open the incident.
- **"a deploy is in progress" or "not in its healthy starting state":** click **Reset everything**, wait for
  "Reset complete" (15-20 s), run A again. Say: "Let me put the shop back to healthy."
- **Rollback action shows Failed:** open its progress list and read the reason aloud. Then Demo controls →
  **Reset everything** and show the recorded screenshots in `docs/screenshots/demo-*.png`.
- **UI shows "Disconnected, retrying":** the page polls every 5 s by itself. If it stays, run `scripts/stop.sh && scripts/start.sh` (about 20 s).
- **Chrome missing or crashing:** generated traffic cannot run. Use the shop tab by hand: three failed checkouts
  in the real browser open the incident the same way (its reporter sends the errors).
- **Nothing works:** walk through `docs/screenshots/` in order: demo-1-healthy, demo-2-broken-incident,
  demo-3-approval-dialog, demo-4-recovered.
