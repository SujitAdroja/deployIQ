"""Drives the running stack over HTTP and checks each scenario's real outcome.

Used by the end-to-end tests and by scripts/check_scenarios.py. It only reads DeployIQ's public
API; the expected causes are checked by the commit message of the deployment DeployIQ blamed.
"""
from __future__ import annotations

import time

import httpx

EXPECT = {
    "A": {"service": "shop-api", "message": "Use explicit amount naming in checkout response",
          "decoy": "Update footer copy for holiday shipping", "kind": "browser_errors"},
    "B": {"service": "shop-api", "message": "Read tax service location from environment", "kind": "failed_deploy"},
    "C": {"service": "shop-web", "message": "Show item count in order summary", "kind": "browser_errors"},
    "D": None,
}


class Demo:
    def __init__(self, base: str = "http://127.0.0.1:8000"):
        self.base = base
        self.http = httpx.Client(base_url=base, timeout=60)

    def get(self, path, **kw):
        r = self.http.get(path, **kw)
        r.raise_for_status()
        return r.json()

    def post(self, path, **kw):
        r = self.http.post(path, **kw)
        if r.status_code >= 400:
            raise RuntimeError(f"POST {path} -> {r.status_code}: {r.text}")
        return r.json()

    def wait(self, fn, timeout=120, every=1.0, what="condition"):
        deadline = time.monotonic() + timeout
        last = None
        while time.monotonic() < deadline:
            last = fn()
            if last:
                return last
            time.sleep(every)
        raise TimeoutError(f"timed out waiting for {what} (last={last!r})")

    def reset(self):
        self.post("/api/demo/reset")
        time.sleep(1)
        self.wait(lambda: not self.get("/api/demo/status")["deployiq"]["resetting"], 180, what="reset")
        self.wait(lambda: len([s for s in self.get("/api/overview")["services"]
                               if s["health"]["live_deployment"]]) == 2, 60, what="services ingested")

    def run_scenario(self, sid: str):
        self.post(f"/api/demo/scenarios/{sid}")
        time.sleep(1)
        self.wait(lambda: (self.get("/api/demo/status")["simulator"]["scenario"] or {}).get("state") in {"done", "error"},
                  240, 2, what=f"scenario {sid}")
        return self.get("/api/demo/status")["simulator"]["scenario"]

    def incidents_settled(self, timeout=90):
        def done():
            incs = self.get("/api/incidents")
            if incs and all(i["investigation"] and i["investigation"]["status"] in {"done", "failed"} for i in incs):
                return incs
            return None
        return self.wait(done, timeout, what="investigations")

    def dep_message(self, dep_id):
        return self.get(f"/api/deployments/{dep_id}")["deployment"]["commit_message"]

    def check(self, sid: str) -> dict:
        """Run one scenario from a clean reset and check the outcome. Returns a report dict."""
        exp = EXPECT[sid]
        self.reset()
        sc = self.run_scenario(sid)
        report = {"scenario": sid, "scenario_state": sc["state"], "ok": False}
        if exp is None:
            time.sleep(8)
            incs = self.get("/api/incidents")
            report.update(incidents=len(incs), ok=len(incs) == 0)
            return report
        incs = self.incidents_settled()
        report["incidents"] = len(incs)
        inc = self.get(f"/api/incidents/{incs[0]['id']}")
        inv = inc["investigations"][0]
        res = inv["result"] or {}
        report.update(incident_id=incs[0]["id"], kind=inc["incident"]["kind"], impact=inc["incident"]["impact"],
                      engine=inv["engine"], status=res.get("status"), cause_service=res.get("cause_service"),
                      cause_deployment=res.get("cause_deployment"),
                      evidence_types=sorted({e["type"] for e in inv["evidence"]}),
                      rejected=len((inv["verification"] or {}).get("rejected", [])),
                      actions=[(a["type"], a["status"]) for a in inc["actions"]])
        report["cause_message"] = self.dep_message(res["cause_deployment"]) if res.get("cause_deployment") else None
        ok = (len(incs) == 1 and inc["incident"]["kind"] == exp["kind"] and res.get("status") == "confirmed"
              and res.get("cause_service") == exp["service"] and report["cause_message"] == exp["message"])
        if exp.get("decoy"):
            ruled = {r["deployment"]: r["why"] for r in res.get("ruled_out", [])}
            decoy_ids = [d for d in ruled if self.dep_message(d) == exp["decoy"]]
            report["decoy_ruled_out"] = bool(decoy_ids)
            ok = ok and bool(decoy_ids)
        report["ok"] = ok
        return report

    def approve(self, action):
        return self.post(f"/api/actions/{action['id']}/approve", json={"target_hash": action["target_hash"]})

    def action(self, inc_id, type_):
        return next(a for a in self.get(f"/api/incidents/{inc_id}")["actions"] if a["type"] == type_)

    def wait_action(self, inc_id, action_id, timeout=180):
        def done():
            a = next(a for a in self.get(f"/api/incidents/{inc_id}")["actions"] if a["id"] == action_id)
            return a if a["status"] in {"succeeded", "failed"} else None
        return self.wait(done, timeout, 1.5, what=f"action {action_id}")
