"""Runs one investigation: choose an engine, run it, verify evidence, store, propose actions."""
from __future__ import annotations

import logging

from sqlalchemy import update

from ..actions import propose_actions
from ..audit import audit
from ..config import get_settings
from ..db import session_scope, utcnow
from ..events import bus
from ..models import Evidence, Incident, Investigation
from .rules import RulesEngine
from .tools import Toolbox
from .verify import verify

log = logging.getLogger("deployiq.investigation")

_llm_factory = None  # tests can inject a stub model here


def set_llm_factory(factory) -> None:
    global _llm_factory
    _llm_factory = factory


def _make_llm_engine():
    from .llm import LLMEngine, default_client
    s = get_settings()
    if _llm_factory is not None:
        return LLMEngine(_llm_factory())
    if s.llm_api_key:
        return LLMEngine(default_client(s))
    return None


def incident_snapshot(inc: Incident) -> dict:
    """What an engine is told about the incident. Deliberately minimal: no scenario labels."""
    return {"id": inc.id, "kind": inc.kind, "title": inc.title, "service_id": inc.service_id,
            "deployment_id": inc.deployment_id, "fingerprint": inc.fingerprint,
            "first_seen_at": inc.first_seen_at.isoformat() + "Z" if inc.first_seen_at else None,
            "error_count": inc.error_count}


def claim(inv_id: int) -> bool:
    with session_scope() as db:
        res = db.execute(update(Investigation).where(Investigation.id == inv_id, Investigation.status == "queued")
                         .values(status="running", started_at=utcnow()))
        return res.rowcount == 1


def run_investigation(inv_id: int) -> None:
    with session_scope() as db:
        inv = db.get(Investigation, inv_id)
        inc = db.get(Incident, inv.incident_id)
        snapshot = incident_snapshot(inc)
        inc.status = "investigating"
    bus.publish("investigation", {"id": inv_id, "incident_id": snapshot["id"], "status": "running"})
    tb = Toolbox(inv_id, snapshot["id"])
    engine_name, fallback, usage = "rules", None, None
    try:
        llm = _make_llm_engine()
        raw = None
        if llm is not None:
            try:
                tb.note("Engine: LLM (read-only tools, bounded steps).")
                raw = llm.investigate(snapshot, tb)
                engine_name, usage = "llm", llm.usage
            except Exception as exc:  # noqa: BLE001 - fall back to rules, labelled
                fallback = f"{exc.__class__.__name__}: {exc}"[:500]
                tb.note(f"LLM engine failed ({fallback}). Falling back to the rules engine.")
                engine_name, usage = "rules (fallback)", getattr(llm, "usage", None)
        if raw is None:
            if engine_name == "rules":
                tb.note("Engine: rules (no LLM_API_KEY set).")
            raw = RulesEngine().investigate(snapshot, tb)
        raw_dump = raw.model_dump()
        final, records, report = verify(raw, tb, snapshot["id"])
        if report["rejected"]:
            tb.note(f"Evidence check rejected {len(report['rejected'])} item(s) that did not match stored data.")
        for n in report["notes"]:
            tb.note(f"Evidence check: {n}")
        with session_scope() as db:
            inv = db.get(Investigation, inv_id)
            inc = db.get(Incident, snapshot["id"])
            inv.engine = engine_name
            inv.fallback_reason = fallback
            inv.raw_result = raw_dump
            inv.result = final.model_dump()
            inv.verification = report
            inv.usage = usage
            for r in records:
                db.add(Evidence(investigation_id=inv_id, **r))
            created = propose_actions(db, inc, inv, final)
            inv.status = "done"
            inv.finished_at = utcnow()
            if inc.status != "resolved":
                inc.status = "identified" if final.status != "inconclusive" else "open"
            audit(db, "investigator", "investigation.finished", "investigation", inv_id, engine=engine_name,
                  status=final.status, cause=final.cause_deployment, actions=[a.id for a in created])
    except Exception as exc:  # noqa: BLE001
        log.exception("investigation %s crashed", inv_id)
        with session_scope() as db:
            inv = db.get(Investigation, inv_id)
            inv.status = "failed"
            inv.error = f"{exc.__class__.__name__}: {exc}"
            inv.finished_at = utcnow()
            inv.engine = engine_name
            inc = db.get(Incident, snapshot["id"])
            if inc.status != "resolved":
                inc.status = "open"
    bus.publish("investigation", {"id": inv_id, "incident_id": snapshot["id"], "status": "finished"})
    bus.publish("incident", {"id": snapshot["id"]})


def reinvestigate(incident_id: int) -> int:
    with session_scope() as db:
        inc = db.get(Incident, incident_id)
        if inc is None:
            raise KeyError(incident_id)
        inv = Investigation(incident_id=incident_id, status="queued")
        db.add(inv)
        db.flush()
        if inc.status != "resolved":
            inc.status = "investigating"
        audit(db, "user", "investigation.requested", "incident", incident_id, investigation=inv.id)
        inv_id = inv.id
    bus.publish("incident", {"id": incident_id})
    return inv_id
