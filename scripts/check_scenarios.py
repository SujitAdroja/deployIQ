"""Run scenarios repeatedly against the running stack and print real results.

    .venv/bin/python scripts/check_scenarios.py A B C D --runs 5
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from demo_client import Demo  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("scenarios", nargs="*", default=["A", "B", "C", "D"])
    ap.add_argument("--runs", type=int, default=1)
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    ap.add_argument("--recover", action="store_true", help="for A: approve the rollback and wait for resolution")
    args = ap.parse_args()
    demo = Demo(args.base)
    totals = {}
    for sid in args.scenarios:
        for n in range(args.runs):
            try:
                rep = demo.check(sid.upper())
                if args.recover and sid.upper() == "A" and rep["ok"]:
                    a = demo.action(rep["incident_id"], "rollback")
                    demo.approve(a)
                    done = demo.wait_action(rep["incident_id"], a["id"])
                    inc = demo.get(f"/api/incidents/{rep['incident_id']}")["incident"]
                    rep["recovered"] = done["status"] == "succeeded" and inc["status"] == "resolved"
                    rep["ok"] = rep["ok"] and rep["recovered"]
            except Exception as exc:  # noqa: BLE001
                rep = {"scenario": sid, "ok": False, "error": str(exc)}
            totals.setdefault(sid, []).append(rep["ok"])
            print(json.dumps(rep), flush=True)
    print("SUMMARY", {k: f"{sum(v)}/{len(v)} passed" for k, v in totals.items()})
    return 0 if all(all(v) for v in totals.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
