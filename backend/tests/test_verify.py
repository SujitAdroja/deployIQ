"""Our code checks every reference and quote; false ones are dropped and status is downgraded."""
from deployiq.investigation.runner import incident_snapshot
from deployiq.investigation.rules import RulesEngine
from deployiq.investigation.schema import EvidenceItem, InvestigationResult
from deployiq.investigation.tools import Toolbox
from deployiq.investigation.verify import verify


def _incident():
    from sqlalchemy import select
    from deployiq.db import session_scope
    from deployiq.models import Incident
    with session_scope() as db:
        inc = db.scalar(select(Incident))
        return incident_snapshot(inc)


def test_rules_engine_confirms_missing_variable(world):
    inc = _incident()
    tb = Toolbox(None, inc["id"])
    raw = RulesEngine().investigate(inc, tb)
    final, records, report = verify(raw, tb, inc["id"])
    assert final.status == "confirmed", report
    assert final.cause_deployment == "dep-bad" and final.cause_commit == "b" * 40
    assert {r["type"] for r in records} >= {"log", "config", "diff"}
    assert report["rejected"] == []
    assert [a.type for a in final.actions] == ["set_env_var"]
    assert "blocked release, not an outage" in final.summary
    assert any(r.deployment == "dpl_web1" for r in final.ruled_out)


def test_false_quote_and_reference_rejected_and_downgraded(world):
    inc = _incident()
    tb = Toolbox(None, inc["id"])
    tb.get_deployment_logs("dep-bad")
    tb.get_commit_diff("b" * 40)
    claimed = InvestigationResult(
        summary="made up", status="confirmed", confidence="high", cause_service="shop-api",
        cause_deployment="dep-bad", cause_commit="b" * 40,
        evidence=[
            EvidenceItem(type="log", ref="dep-bad", quote="Database connection refused", why="invented"),
            EvidenceItem(type="diff", ref="deadbeef", quote="TAX_SERVICE_URL", why="wrong commit"),
            EvidenceItem(type="log", ref="dep-does-not-exist", quote="KeyError", why="bad ref"),
            EvidenceItem(type="deployment", ref="dep-bad", quote="provider_status=update_failed", why="real"),
        ])
    final, records, report = verify(claimed, tb, inc["id"])
    assert len(report["rejected"]) == 3
    assert [r["type"] for r in records] == ["deployment"]
    assert final.status == "hypothesis"
    assert final.confidence == "medium"


def test_confirmed_needs_two_types_including_strong(world):
    inc = _incident()
    tb = Toolbox(None, inc["id"])
    tb.get_deployment_logs("dep-bad")
    one_type = InvestigationResult(
        summary="s", status="confirmed", confidence="high", cause_service="shop-api", cause_deployment="dep-bad",
        evidence=[EvidenceItem(type="log", ref="dep-bad", quote="KeyError: 'TAX_SERVICE_URL'"),
                  EvidenceItem(type="log", ref="dep-bad", quote="Exited with status 1")])
    final, _records, _ = verify(one_type, tb, inc["id"])
    assert final.status == "hypothesis"
    two_types = one_type.model_copy(deep=True)
    two_types.status = "confirmed"
    two_types.evidence.append(EvidenceItem(type="deployment", ref="dep-bad", quote="provider_status=update_failed"))
    final2, _r, _ = verify(two_types, tb, inc["id"])
    assert final2.status == "confirmed"


def test_unknown_cause_deployment_removed(world):
    inc = _incident()
    tb = Toolbox(None, inc["id"])
    res = InvestigationResult(summary="s", status="hypothesis", confidence="medium", cause_service="shop-api",
                              cause_deployment="dep-ghost", evidence=[])
    final, _r, report = verify(res, tb, inc["id"])
    assert final.cause_deployment is None
    assert final.status == "inconclusive"
