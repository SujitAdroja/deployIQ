"""Approval rules: nothing runs without approval; a double approval runs once."""
import pytest
from sqlalchemy import select

from deployiq import actions
from deployiq.connectors.base import NService
from fakes import dep


def _setup_rollback(world):
    """Make the world have a live bad deploy with an earlier good one, and propose a rollback."""
    from deployiq.db import session_scope
    from deployiq.ingest import poll_once
    from deployiq.investigation.schema import InvestigationResult, ProposedAction
    from deployiq.models import Incident, Investigation
    reg, render, src = world
    render.deployments["srv-api"] = [
        dep("render", "srv-api", "dep-new", "live", "b" * 40, "rename", 12, "live"),
        dep("render", "srv-api", "dep-good", "superseded", "a" * 40, "ok", 0, "deactivated"),
    ]
    poll_once()
    with session_scope() as db:
        inc = db.scalar(select(Incident))
        inv = db.scalar(select(Investigation))
        res = InvestigationResult(summary="s", status="confirmed", confidence="high", cause_service="shop-api",
                                  cause_deployment="dep-new", actions=[ProposedAction(type="rollback")])
        created = actions.propose_actions(db, inc, inv, res)
        return created[0].id, created[0].target_hash, created[0].target, render


def test_proposed_action_targets_previous_good(world):
    aid, h, target, _ = _setup_rollback(world)
    assert target["target_deployment"] == "dep-good" and target["current_deployment"] == "dep-new"
    assert len(h) == 64


def test_cannot_run_without_approval(world):
    aid, h, _t, render = _setup_rollback(world)
    assert actions.claim(aid) is False      # proposed, not approved
    assert render.calls == []


def test_double_approval_runs_once(world, monkeypatch):
    aid, h, _t, render = _setup_rollback(world)
    runs = []
    monkeypatch.setattr(actions, "_run_rollback", lambda target, step: (runs.append(target) or ({}, "ok")))
    actions.approve(aid, h)
    with pytest.raises(actions.ActionConflict):
        actions.approve(aid, h)
    assert actions.claim(aid) is True
    assert actions.claim(aid) is False       # a second worker cannot claim it
    actions.execute(aid)
    assert len(runs) == 1
    from deployiq.db import session_scope
    from deployiq.models import Action, AuditLog
    with session_scope() as db:
        assert db.get(Action, aid).status == "succeeded"
        log = [a.action for a in db.scalars(select(AuditLog).where(AuditLog.entity_id == str(aid)))]
    assert log.count("action.approved") == 1 and "action.succeeded" in log


def test_approval_bound_to_exact_target(world):
    aid, h, _t, _r = _setup_rollback(world)
    with pytest.raises(actions.ActionConflict, match="target changed"):
        actions.approve(aid, "0" * 64)


def test_rejected_action_cannot_be_approved(world):
    aid, h, _t, _r = _setup_rollback(world)
    actions.reject(aid)
    with pytest.raises(actions.ActionConflict):
        actions.approve(aid, h)


def test_real_mode_rollback_refused_without_flag(world, monkeypatch):
    """With a real-mode provider and ALLOW_REAL_ACTIONS=false the approved rollback fails safely."""
    from deployiq import config
    monkeypatch.setenv("ALLOW_REAL_ACTIONS", "false")
    config.get_settings.cache_clear()
    aid, h, _t, render = _setup_rollback(world)
    render.mode = "real"
    actions.approve(aid, h)
    assert actions.claim(aid)
    actions.execute(aid)
    from deployiq.db import session_scope
    from deployiq.models import Action
    with session_scope() as db:
        a = db.get(Action, aid)
        assert a.status == "failed" and "ALLOW_REAL_ACTIONS" in a.error
    assert render.calls == []
