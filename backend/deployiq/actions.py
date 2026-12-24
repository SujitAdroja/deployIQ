"""Proposed actions, approval and execution.

The investigator only proposes. A person approves one exact action and target (checked with a
hash of the target). Approval is a conditional state change, so a double approval runs once.
Every step goes to the audit log.
"""
from __future__ import annotations

import hashlib
import json
import logging
import time

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from . import fixes
from .audit import audit
from .connectors.base import ProviderError
from .connectors.registry import get_registry
from .db import session_scope, utcnow
from .events import bus
from .ingest import nservice, poll_once
from .investigation.schema import InvestigationResult
from .investigation.tools import previous_good
from .models import Action, Deployment, Incident, Investigation, Service

log = logging.getLogger("deployiq.actions")
LIVE_TIMEOUT_S = 90
CHECK_RUN_TIMEOUT_S = 120


class ActionConflict(Exception):
    pass


def target_hash(type_: str, target: dict) -> str:
    return hashlib.sha256(json.dumps({"type": type_, "target": target}, sort_keys=True).encode()).hexdigest()


def current_live(db: Session, service_id: str) -> Deployment | None:
    return db.scalar(select(Deployment).where(Deployment.service_id == service_id, Deployment.status == "live")
                     .order_by(Deployment.finished_at.desc()))


def propose_actions(db: Session, incident: Incident, inv: Investigation, result: InvestigationResult) -> list[Action]:
    reg = get_registry()
    created: list[Action] = []
    notes: list[str] = []
    cause = db.get(Deployment, result.cause_deployment) if result.cause_deployment else None
    for pa in result.actions:
        a = None
        if pa.type == "rollback":
            if not cause or cause.status == "failed":
                notes.append("rollback not proposed: the cause deployment never served traffic")
                continue
            svc = db.get(Service, cause.service_id)
            live = current_live(db, svc.id)
            target = previous_good(db, cause)
            if not live or not target:
                notes.append("rollback not proposed: no earlier working deployment found")
                continue
            if live.commit_sha != cause.commit_sha:
                notes.append("rollback not proposed: the cause deployment is no longer serving")
                continue
            conn = reg.providers.get(svc.provider)
            mode = conn.mode if conn else "unknown"
            if svc.provider == "render":
                effects = [f"Render starts a new deploy of {svc.name} that reuses the build of {target.id} "
                           f"(commit {target.commit_sha[:7]}).",
                           f"Render leaves auto-deploy on after a rollback, so DeployIQ also turns auto-deploy OFF for "
                           f"{svc.name}. New commits will not deploy until you turn it back on."]
            else:
                effects = [f"Vercel points production for {svc.name} back at deployment {target.id} "
                           f"(commit {target.commit_sha[:7]}). No rebuild.",
                           "After an instant rollback Vercel stops promoting new deployments automatically until you "
                           "promote one."]
            effects.append("DeployIQ then runs a verification check (real browser checkouts) before closing the incident.")
            if mode == "sim":
                effects.append("Simulated provider: this acts on local processes started by the simulator.")
            tgt = {"service_id": svc.id, "service_name": svc.name, "provider": svc.provider, "mode": mode,
                   "provider_service_id": svc.provider_service_id,
                   "current_deployment": live.id, "current_commit": live.commit_sha,
                   "current_message": (live.commit_message or "").splitlines()[0] if live.commit_message else "",
                   "target_deployment": target.id, "target_commit": target.commit_sha,
                   "target_message": (target.commit_message or "").splitlines()[0] if target.commit_message else ""}
            a = Action(type="rollback", title=f"Roll back {svc.name} to {target.commit_sha[:7]}", target=tgt,
                       why=pa.why, risk=pa.risk, side_effects=effects, params={})
        elif pa.type == "pull_request":
            if not reg.source or not pa.params.get("file"):
                continue
            try:
                fix = fixes.build_fix(pa.params, reg.source)
            except (fixes.FixError, ProviderError) as exc:
                notes.append(f"fix PR not proposed: {exc}")
                continue
            tgt = {"repo": getattr(reg.source, "repo", "repo"), "base": "main", "files": sorted(fix["files"]),
                   "mode": reg.source.mode, "fix": pa.params}
            effects = ["Creates a branch and one commit in the repository and opens a pull request.",
                       "Runs the repository's tests on the branch and shows the result.",
                       "Never merges. A person reviews and merges."]
            if reg.source.mode == "sim":
                effects.append("Simulated GitHub: the branch and commit are real, in the local sample repo.")
            a = Action(type="pull_request", title=fix["title"], target=tgt, why=pa.why, risk=pa.risk,
                       side_effects=effects, params={"fix": pa.params, "preview": fix["preview"]})
        elif pa.type == "set_env_var":
            svc = db.get(Service, pa.params.get("service") or result.cause_service or "")
            name = pa.params.get("name")
            if not svc or not name:
                continue
            tgt = {"service_id": svc.id, "service_name": svc.name, "provider": svc.provider, "name": name,
                   "mode": reg.providers[svc.provider].mode if svc.provider in reg.providers else "unknown"}
            effects = [f"DeployIQ does not set or invent values. Set {name} on {svc.name} in {svc.provider.title()} "
                       f"yourself first.",
                       f"On approval DeployIQ checks that {name} is now present (by name only), triggers a redeploy and "
                       f"waits for it to pass its health check."]
            a = Action(type="set_env_var", title=f"Set {name} on {svc.name}, then redeploy", target=tgt, why=pa.why,
                       risk=pa.risk, side_effects=effects, params={})
        if a is None:
            continue
        a.incident_id = incident.id
        a.investigation_id = inv.id
        a.target_hash = target_hash(a.type, a.target)
        dup = db.scalar(select(Action).where(Action.incident_id == incident.id, Action.target_hash == a.target_hash,
                                             Action.status.in_(["proposed", "approved", "running"])))
        if dup:
            continue
        db.add(a)
        db.flush()
        audit(db, "investigator", "action.proposed", "action", a.id, type=a.type, target=a.target)
        created.append(a)
    if notes:
        inv.verification = {**(inv.verification or {}), "action_notes": notes}
    return created


def approve(action_id: int, expected_hash: str, actor: str = "user") -> Action:
    with session_scope() as db:
        res = db.execute(update(Action).where(Action.id == action_id, Action.status == "proposed",
                                              Action.target_hash == expected_hash)
                         .values(status="approved", approved_at=utcnow()))
        a = db.get(Action, action_id)
        if a is None:
            raise KeyError(action_id)
        if res.rowcount != 1:
            if a.status != "proposed":
                raise ActionConflict(f"action is already {a.status}; it will not run again")
            raise ActionConflict("the action's target changed since it was shown; review it again")
        audit(db, actor, "action.approved", "action", a.id, type=a.type, target=a.target)
    bus.publish("action", {"id": action_id, "status": "approved"})
    return a


def reject(action_id: int, actor: str = "user") -> Action:
    with session_scope() as db:
        res = db.execute(update(Action).where(Action.id == action_id, Action.status == "proposed")
                         .values(status="rejected", finished_at=utcnow()))
        a = db.get(Action, action_id)
        if a is None:
            raise KeyError(action_id)
        if res.rowcount != 1:
            raise ActionConflict(f"action is already {a.status}")
        audit(db, actor, "action.rejected", "action", a.id, type=a.type)
    bus.publish("action", {"id": action_id, "status": "rejected"})
    return a


def claim(action_id: int) -> bool:
    with session_scope() as db:
        res = db.execute(update(Action).where(Action.id == action_id, Action.status == "approved")
                         .values(status="running", started_at=utcnow()))
        return res.rowcount == 1


def execute(action_id: int) -> None:
    """Run an approved action. Only the worker calls this, after `claim` succeeded."""
    with session_scope() as db:
        a = db.get(Action, action_id)
        inc = db.get(Incident, a.incident_id)
        if inc.status != "resolved":
            inc.status = "mitigating"
        audit(db, "system", "action.started", "action", a.id, type=a.type)
        type_, target, params, incident_id = a.type, dict(a.target), dict(a.params), a.incident_id
    bus.publish("action", {"id": action_id, "status": "running"})
    bus.publish("incident", {"id": incident_id})
    progress: list[str] = []

    def step(text: str) -> None:
        progress.append(text)
        with session_scope() as db:
            a = db.get(Action, action_id)
            a.result = {**(a.result or {}), "progress": list(progress)}
            audit(db, "system", "action.step", "action", action_id, text=text)
        bus.publish("action", {"id": action_id, "status": "running", "progress": text})

    status, result, error, resolve_note = "failed", {}, None, None
    try:
        if type_ == "rollback":
            result, resolve_note = _run_rollback(target, step)
        elif type_ == "pull_request":
            result = _run_pull_request(incident_id, action_id, params, step)
        elif type_ == "set_env_var":
            result, resolve_note = _run_env_redeploy(target, step)
        status = "succeeded"
    except Exception as exc:  # noqa: BLE001 - every failure is recorded on the action
        log.warning("action %s failed: %s", action_id, exc)
        error = str(exc)
        result = {**result, **getattr(exc, "partial", {})}
    with session_scope() as db:
        a = db.get(Action, action_id)
        a.status = status
        a.error = error
        a.result = {**(a.result or {}), **result, "progress": progress}
        a.finished_at = utcnow()
        audit(db, "system", f"action.{status}", "action", a.id, error=error)
        inc = db.get(Incident, incident_id)
        if resolve_note and status == "succeeded":
            inc.status = "resolved"
            inc.resolved_at = utcnow()
            inc.resolution = resolve_note
            audit(db, "system", "incident.resolved", "incident", inc.id, note=resolve_note)
        elif inc.status == "mitigating":
            inc.status = "identified"
        if status == "failed" and type_ == "set_env_var":
            # Let the person retry after fixing the setting.
            retry = Action(incident_id=a.incident_id, investigation_id=a.investigation_id, type=a.type, title=a.title,
                           target=a.target, target_hash=a.target_hash, why=a.why, risk=a.risk,
                           side_effects=a.side_effects, params=a.params)
            db.add(retry)
            db.flush()
            audit(db, "system", "action.reproposed", "action", retry.id, after=a.id)
    bus.publish("action", {"id": action_id, "status": status})
    bus.publish("incident", {"id": incident_id})


class StepFailed(Exception):
    def __init__(self, msg: str, partial: dict | None = None):
        super().__init__(msg)
        self.partial = partial or {}


def _service_row(service_id: str) -> Service:
    with session_scope() as db:
        return db.get(Service, service_id)


def _wait_live(service_id: str, commit: str, after_ts=None, timeout: float = LIVE_TIMEOUT_S) -> Deployment | None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        poll_once()
        with session_scope() as db:
            live = current_live(db, service_id)
            if live and live.commit_sha == commit and (after_ts is None or (live.finished_at and live.finished_at >= after_ts)):
                return live
        time.sleep(1.0)
    return None


def _run_check(step) -> dict:
    reg = get_registry()
    if reg.check is None:
        step("No verification check is configured for real providers (set CHECK_URL); skipping.")
        return {"passed": False, "summary": "no check configured"}
    step(f"Running verification: {reg.check.name}")
    check = reg.check.run(sessions=3)
    step(f"Verification {'passed' if check['passed'] else 'FAILED'}: {check['summary']}")
    return check


def _run_rollback(target: dict, step) -> tuple[dict, str | None]:
    reg = get_registry()
    svc = _service_row(target["service_id"])
    conn = reg.providers[svc.provider]
    ns = nservice(svc)
    started = utcnow()
    step(f"Asking {svc.provider.title()} to roll {svc.name} back to {target['target_deployment']} "
         f"(commit {target['target_commit'][:7]})")
    resp = conn.rollback(ns, target["target_deployment"])
    result = {"provider_response": resp}
    if svc.provider == "render":
        step(f"Turning auto-deploy off for {svc.name} (Render leaves it on after a rollback)")
        result["auto_deploy"] = conn.set_auto_deploy(ns, False)
    step(f"Waiting for {svc.name} to serve commit {target['target_commit'][:7]}")
    live = _wait_live(svc.id, target["target_commit"], after_ts=None if svc.provider == "vercel" else started)
    if not live:
        raise StepFailed(f"{svc.name} did not go live on {target['target_commit'][:7]} within {LIVE_TIMEOUT_S}s", result)
    result["live_deployment"] = live.id
    step(f"{svc.name} is live on {live.commit_sha[:7]} (deployment {live.id})")
    check = _run_check(step)
    result["check"] = check
    if not check["passed"]:
        raise StepFailed("rollback went live but the verification check did not pass", result)
    return result, (f"Rolled back {svc.name} to {target['target_commit'][:7]} (deployment {live.id}). "
                    f"Verification passed: {check['summary']}.")


def _run_pull_request(incident_id: int, action_id: int, params: dict, step) -> dict:
    reg = get_registry()
    src = reg.source
    if not src:
        raise StepFailed("no source connector configured")
    step("Building the patch from the current main branch")
    fix = fixes.build_fix(params["fix"], src)
    branch = f"deployiq/incident-{incident_id}-fix-{action_id}"
    step(f"Creating branch {branch}, committing and opening a pull request")
    pr = src.open_pull_request(branch=branch, base="main", files=fix["files"], title=fix["title"], body=fix["body"],
                               commit_message=fix["commit_message"])
    result = {"pr": pr, "merged": False}
    step(f"Opened pull request #{pr['number']} ({pr['head_sha'][:7]}); waiting for tests")
    deadline = time.monotonic() + CHECK_RUN_TIMEOUT_S
    runs: list[dict] = []
    while time.monotonic() < deadline:
        runs = src.get_check_runs(pr["head_sha"])
        if runs and all(r["status"] == "completed" for r in runs):
            break
        time.sleep(1.5)
    result["checks"] = runs
    if not runs:
        step("No test results reported yet")
    else:
        for r in runs:
            step(f"Check {r['name']}: {r['conclusion'] or r['status']}" + (f" ({r['summary']})" if r.get("summary") else ""))
    result["tests_passed"] = bool(runs) and all(r.get("conclusion") == "success" for r in runs)
    return result


def _run_env_redeploy(target: dict, step) -> tuple[dict, str | None]:
    reg = get_registry()
    svc = _service_row(target["service_id"])
    conn = reg.providers[svc.provider]
    ns = nservice(svc)
    name = target["name"]
    step(f"Checking that {name} is configured on {svc.name} (names only)")
    if name not in conn.list_env_var_names(ns):
        raise StepFailed(f"{name} is still not set on {svc.name}. Set it in {svc.provider.title()}, then approve the "
                         f"new copy of this action.")
    step(f"{name} is present. Triggering a redeploy of {svc.name}")
    resp = conn.trigger_deploy(ns)
    dep_id = (resp.get("deploy") or {}).get("id")
    result = {"redeploy": dep_id}
    deadline = time.monotonic() + LIVE_TIMEOUT_S
    final = None
    while time.monotonic() < deadline:
        poll_once()
        with session_scope() as db:
            d = db.get(Deployment, dep_id) if dep_id else None
            if d and d.status in {"live", "failed", "cancelled"}:
                final = (d.status, d.commit_sha)
                break
        time.sleep(1.0)
    if not final:
        raise StepFailed(f"redeploy {dep_id} did not finish within {LIVE_TIMEOUT_S}s", result)
    if final[0] != "live":
        raise StepFailed(f"redeploy {dep_id} {final[0]}; check its logs", result)
    step(f"Redeploy {dep_id} is live on {final[1][:7]}")
    check = _run_check(step)
    result["check"] = check
    if not check["passed"]:
        raise StepFailed("redeploy went live but the verification check did not pass", result)
    return result, f"{name} set on {svc.name}; redeploy {dep_id} is live and verification passed: {check['summary']}."
