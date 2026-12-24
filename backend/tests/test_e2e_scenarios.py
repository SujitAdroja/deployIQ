"""Scenarios A-D end to end on real simulated deploys, checking the actual cause."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from demo_client import Demo  # noqa: E402

pytestmark = pytest.mark.e2e


@pytest.fixture(scope="module")
def demo(e2e_stack):
    return Demo(e2e_stack["api"])


def test_scenario_a_api_rename_with_decoy(demo):
    rep = demo.check("A")
    assert rep["incidents"] == 1, rep
    assert rep["status"] == "confirmed" and rep["cause_service"] == "shop-api", rep
    assert rep["cause_message"] == "Use explicit amount naming in checkout response", rep
    assert rep["decoy_ruled_out"], rep
    assert rep["rejected"] == 0 and "diff" in rep["evidence_types"], rep
    # Fix PR: real branch and commit, tests run on it, never merged.
    pr = demo.action(rep["incident_id"], "pull_request")
    demo.approve(pr)
    done = demo.wait_action(rep["incident_id"], pr["id"])
    assert done["status"] == "succeeded", done
    assert done["result"]["tests_passed"] is True, done["result"]["checks"]
    patch = done["result"]["pr"]["files"][0]["patch"]
    assert '+        "total": round(total, 2),' in patch and '"total_amount": round(total, 2)' in patch
    assert done["result"]["merged"] is False
    # Rollback recovers checkout and closes the incident after a passing check.
    rb = demo.action(rep["incident_id"], "rollback")
    demo.approve(rb)
    done = demo.wait_action(rep["incident_id"], rb["id"])
    assert done["status"] == "succeeded", done
    inc = demo.get(f"/api/incidents/{rep['incident_id']}")["incident"]
    assert inc["status"] == "resolved" and "checkouts succeeded" in inc["resolution"]
    svc = next(s for s in demo.get("/api/services") if s["id"] == "shop-api")
    assert svc["auto_deploy"] is False


def test_scenario_b_missing_env_var_blocked_release(demo):
    rep = demo.check("B")
    assert rep["incidents"] == 1 and rep["kind"] == "failed_deploy", rep
    assert rep["impact"] == "blocked_release", rep
    assert rep["status"] == "confirmed" and rep["cause_message"] == "Read tax service location from environment", rep
    assert {"log", "config", "diff"} <= set(rep["evidence_types"]), rep
    assert rep["actions"] == [("set_env_var", "proposed")], rep
    # Approving before the variable exists fails safely and offers the action again.
    a = demo.action(rep["incident_id"], "set_env_var")
    demo.approve(a)
    first = demo.wait_action(rep["incident_id"], a["id"])
    assert first["status"] == "failed" and "still not set" in first["error"]
    demo.post("/api/demo/env", json={"service": "shop-api", "name": "TAX_SERVICE_URL", "value": "https://tax.example.test"})
    again = next(x for x in demo.get(f"/api/incidents/{rep['incident_id']}")["actions"] if x["status"] == "proposed")
    demo.approve(again)
    done = demo.wait_action(rep["incident_id"], again["id"])
    assert done["status"] == "succeeded", done
    assert demo.get(f"/api/incidents/{rep['incident_id']}")["incident"]["status"] == "resolved"


def test_scenario_c_web_bug(demo):
    rep = demo.check("C")
    assert rep["incidents"] == 1, rep
    assert rep["status"] == "confirmed" and rep["cause_service"] == "shop-web", rep
    assert rep["cause_message"] == "Show item count in order summary", rep


def test_scenario_d_harmless_deploy_opens_nothing(demo):
    rep = demo.check("D")
    assert rep["incidents"] == 0, rep
