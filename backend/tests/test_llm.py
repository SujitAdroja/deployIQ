"""LLM engine with a stubbed model: same tools, same output contract, verified by our code."""
from sqlalchemy import select

from stub_llm import FailingClient, ScriptedClient, submit, text, tool_use


def _run_inv():
    from deployiq.db import session_scope
    from deployiq.investigation.runner import claim, run_investigation
    from deployiq.models import Action, Evidence, Investigation, InvestigationStep
    with session_scope() as db:
        inv_id = db.scalar(select(Investigation.id))
    assert claim(inv_id)
    run_investigation(inv_id)
    with session_scope() as db:
        inv = db.get(Investigation, inv_id)
        steps = [s.tool for s in db.scalars(select(InvestigationStep).where(InvestigationStep.investigation_id == inv_id))]
        ev = list(db.scalars(select(Evidence)))
        acts = list(db.scalars(select(Action)))
        return inv, steps, ev, acts


def test_llm_engine_with_stub_model(world):
    from deployiq.investigation.runner import set_llm_factory
    client = ScriptedClient([
        [text("Looking at the failed deploy."), tool_use("get_deployment_logs", {"deployment_id": "dep-bad"})],
        [tool_use("list_env_var_names", {"service_id": "shop-api"}), tool_use("get_commit_diff", {"sha": "b" * 40})],
        [submit({"summary": "shop-api fails at startup: TAX_SERVICE_URL is not set.", "status": "confirmed",
                 "confidence": "high", "cause_service": "shop-api", "cause_deployment": "dep-bad", "cause_commit": "bbbbbbb",
                 "evidence": [
                     {"type": "log", "ref": "dep-bad", "quote": "KeyError: 'TAX_SERVICE_URL'", "why": "crash"},
                     {"type": "config", "ref": "shop-api", "quote": "DATABASE_URL, LOG_LEVEL, PAYMENTS_SECRET_KEY", "why": "not set"},
                     {"type": "diff", "ref": "b" * 40, "quote": 'TAX_SERVICE_URL = os.environ["TAX_SERVICE_URL"]', "why": "new read"}],
                 "ruled_out": [{"deployment": "dpl_web1", "why": "other service"}],
                 "actions": [{"type": "set_env_var", "why": "set it", "risk": "low", "params": {"name": "TAX_SERVICE_URL"}}],
                 "verify": ["redeploy goes live"]})],
    ])
    set_llm_factory(lambda: client)
    inv, steps, ev, acts = _run_inv()
    assert inv.engine == "llm" and inv.status == "done"
    assert inv.result["status"] == "confirmed"
    assert inv.result["cause_commit"] == "b" * 40           # normalised from the deployment, not the model's prefix
    assert {e.type for e in ev} == {"log", "config", "diff"}
    assert steps.count("get_deployment_logs") == 1 and "list_env_var_names" in steps
    assert [a.type for a in acts] == ["set_env_var"] and acts[0].status == "proposed"
    assert inv.usage["turns"] == 3 and inv.usage["model"] == "stub-model"
    # Tools offered to the model are read-only plus submit_result.
    names = {t["name"] for t in client.requests[0]["tools"]}
    assert "submit_result" in names and not any(n.startswith(("rollback", "approve", "set_")) for n in names)


def test_llm_failure_falls_back_to_rules_with_label(world):
    from deployiq.investigation.runner import set_llm_factory
    set_llm_factory(lambda: FailingClient())
    inv, steps, ev, acts = _run_inv()
    assert inv.engine == "rules (fallback)"
    assert "unreachable" in inv.fallback_reason
    assert inv.result["status"] == "confirmed"


def test_llm_step_limit(world):
    from deployiq.investigation.runner import set_llm_factory
    loop = [[tool_use("get_recent_deployments", {})] for _ in range(50)]
    set_llm_factory(lambda: ScriptedClient(loop))
    inv, steps, _ev, _acts = _run_inv()
    assert inv.engine == "rules (fallback)" and "steps" in inv.fallback_reason
