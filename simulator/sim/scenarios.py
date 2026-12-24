"""Demo scenarios. Each one makes ordinary commits on main, lets auto-deploy pick them up,
waits for the deploys to finish, then sends generated browser traffic to the shop."""
from __future__ import annotations

import asyncio
import logging

from . import shopgen, traffic
from .engine import Engine, iso, now_ts

log = logging.getLogger("sim.scenarios")

SCENARIOS = {
    "A": {
        "title": "API field rename with a decoy web deploy",
        "expect": "Both deploys succeed; checkout breaks in the browser.",
        "pre": [("api/app.py", '"total": round(total, 2)'), ("web/index.html", "Orders ship in two working days.</footer>")],
        "commits": [shopgen.commit_api_rename, shopgen.commit_web_footer],
    },
    "B": {
        "title": "API commit needs an environment variable that is not set",
        "expect": "API deploy fails its health check; the previous version keeps serving.",
        "pre": [("api/app.py", "SHIPPING_FLAT = 4.99"), ("api/app.py", '"total": round(total, 2)')],
        "commits": [shopgen.commit_api_env],
    },
    "C": {
        "title": "Web commit introduces a bug in the page",
        "expect": "Web deploy succeeds; checkout breaks in the browser.",
        "pre": [("web/app.js", "order.line_count + ' line(s)'")],
        "commits": [shopgen.commit_web_item_count],
    },
    "D": {
        "title": "Harmless API deploy",
        "expect": "Deploy succeeds and checkout keeps working.",
        "pre": [("api/catalog.py", '"USB-C rechargeable, three modes."')],
        "commits": [shopgen.commit_api_copy],
    },
}


def precheck(engine: Engine, scenario_id: str) -> str | None:
    sc = SCENARIOS.get(scenario_id)
    if not sc:
        return "unknown scenario"
    if engine.resetting:
        return "a reset is in progress"
    if engine.scenario and engine.scenario.get("state") == "running":
        return f"scenario {engine.scenario['id']} is still running"
    if engine.busy():
        return "a deploy is in progress; wait for it to finish"
    for rel, needle in sc["pre"]:
        if not shopgen.precondition_ok(rel, needle):
            return "the sample repo is not in its healthy starting state for this scenario; run reset first"
    return None


async def run(engine: Engine, scenario_id: str, sessions: int = 6) -> None:
    sc = SCENARIOS[scenario_id]
    state = {"id": scenario_id, "title": sc["title"], "state": "running", "started_at": iso(now_ts()), "steps": []}
    engine.scenario = state

    def step(text: str) -> None:
        state["steps"].append({"at": iso(now_ts()), "text": text})
        engine.note(f"Scenario {scenario_id}: {text}")

    try:
        created = []
        for i, commit_fn in enumerate(sc["commits"]):
            if i:
                await asyncio.sleep(2.5)   # second commit lands a moment later, as in real life
            sha = await asyncio.to_thread(commit_fn)
            step(f"pushed commit {sha[:7]} to main")
            created += await engine.check_push()
        tasks = [engine.tasks[d.id] for d in created if d.id in engine.tasks]
        if tasks:
            step(f"waiting for {len(tasks)} deploy(s)")
            await asyncio.wait(tasks, timeout=90)
        for d in created:
            step(f"deploy {d.id} for {engine.services[d.service_id].name} finished: {d.status}")
        await asyncio.sleep(1.0)
        step(f"sending generated browser traffic ({sessions} sessions)")
        result = await traffic.run_sessions(sessions)
        engine.traffic = {"at": iso(now_ts()), "source": f"scenario {scenario_id}", **result}
        if result.get("ok"):
            step(f"traffic finished: {result['passed']} checkouts succeeded, {result['failed']} failed")
        else:
            step(f"traffic could not run: {result.get('error')}")
        state["state"] = "done"
    except Exception as exc:  # noqa: BLE001
        log.exception("scenario failed")
        step(f"error: {exc}")
        state["state"] = "error"
    state["finished_at"] = iso(now_ts())
