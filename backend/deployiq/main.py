"""DeployIQ API. Single-user, local; binds to 127.0.0.1."""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from datetime import timedelta
from typing import Literal

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import delete, func, or_, select

from . import actions as actions_mod
from .ask import answer_question, FIXED_QUESTIONS
from .config import get_settings
from .connectors.registry import get_registry
from .db import init_engine, session_scope, utcnow
from .detection import ingest_browser_error
from .events import bus
from .ingest import connection_status, nservice, poll_once
from .investigation.runner import reinvestigate
from .investigation.tools import fetch_logs, previous_good
from .models import (Action, AuditLog, Deployment, ErrorEvent, Evidence, Incident, Investigation, InvestigationStep,
                     Service, ServiceLink)
from .worker import worker

log = logging.getLogger("deployiq")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    init_engine()
    bus.bind(asyncio.get_running_loop())
    task = asyncio.create_task(worker.run())
    yield
    task.cancel()


app = FastAPI(title="DeployIQ", lifespan=lifespan)
_s = get_settings()
app.add_middleware(CORSMiddleware, allow_origins=_s.cors_origins, allow_methods=["GET", "POST"],
                   allow_headers=["Content-Type"], allow_credentials=False)


@app.exception_handler(actions_mod.ActionConflict)
async def _conflict(_req, exc):
    return JSONResponse(status_code=409, content={"error": str(exc)})


def iso(dt) -> str | None:
    return dt.isoformat() + "Z" if dt else None


def first_line(text: str | None) -> str | None:
    return text.splitlines()[0] if text else text


# ============================================================================ serialisers
def ser_service(s: Service) -> dict:
    return {"id": s.id, "name": s.name, "provider": s.provider, "provider_service_id": s.provider_service_id,
            "kind": s.kind, "url": s.url, "repo": s.repo, "root_dir": s.root_dir, "auto_deploy": s.auto_deploy}


def ser_dep(d: Deployment) -> dict:
    return {"id": d.id, "service_id": d.service_id, "provider": d.provider, "environment": d.environment,
            "commit_sha": d.commit_sha, "commit_message": first_line(d.commit_message), "author": d.author,
            "status": d.status, "provider_status": d.provider_status, "trigger": d.trigger,
            "created_at": iso(d.created_at), "started_at": iso(d.started_at), "finished_at": iso(d.finished_at),
            "duration_s": d.duration_s}


def ser_incident(i: Incident) -> dict:
    return {"id": i.id, "title": i.title, "kind": i.kind, "status": i.status, "impact": i.impact,
            "service_id": i.service_id, "deployment_id": i.deployment_id, "error_count": i.error_count,
            "opened_at": iso(i.opened_at), "first_seen_at": iso(i.first_seen_at), "last_seen_at": iso(i.last_seen_at),
            "resolved_at": iso(i.resolved_at), "resolution": i.resolution, "fingerprint": i.fingerprint}


def ser_action(a: Action) -> dict:
    return {"id": a.id, "incident_id": a.incident_id, "type": a.type, "status": a.status, "title": a.title,
            "target": a.target, "target_hash": a.target_hash, "why": a.why, "risk": a.risk,
            "side_effects": a.side_effects, "params": a.params, "result": a.result, "error": a.error,
            "created_at": iso(a.created_at), "approved_at": iso(a.approved_at), "finished_at": iso(a.finished_at)}


def service_health(db, svc: Service) -> dict:
    live = db.scalar(select(Deployment).where(Deployment.service_id == svc.id, Deployment.status == "live")
                     .order_by(Deployment.finished_at.desc()))
    latest = db.scalar(select(Deployment).where(Deployment.service_id == svc.id).order_by(Deployment.created_at.desc()))
    # Errors from the last 2 minutes that are not part of an incident already resolved.
    resolved_ids = select(Incident.id).where(Incident.status == "resolved")
    recent_errors = db.scalar(select(func.count()).select_from(ErrorEvent).where(
        ErrorEvent.service_id == svc.id, ErrorEvent.received_at >= utcnow() - timedelta(minutes=2),
        or_(ErrorEvent.incident_id.is_(None), ErrorEvent.incident_id.not_in(resolved_ids)))) or 0
    open_incidents = list(db.scalars(select(Incident).where(Incident.status != "resolved", or_(
        Incident.service_id == svc.id))))
    cause_of = []
    for inc in db.scalars(select(Incident).where(Incident.status != "resolved")):
        inv = db.scalar(select(Investigation).where(Investigation.incident_id == inc.id, Investigation.status == "done")
                        .order_by(Investigation.id.desc()))
        if inv and (inv.result or {}).get("cause_service") == svc.id:
            cause_of.append(inc.id)
    if not live:
        app_health = "down"
    elif any(i.impact == "outage" for i in open_incidents) or recent_errors >= 3:
        app_health = "degraded"
    else:
        app_health = "healthy"
    return {
        "provider_status": latest.status if latest else "unknown",
        "provider_status_raw": latest.provider_status if latest else None,
        "live_deployment": ser_dep(live) if live else None,
        "latest_deployment": ser_dep(latest) if latest else None,
        "app_health": app_health, "recent_errors": recent_errors,
        "open_incidents": [i.id for i in open_incidents], "suspected_cause_of": cause_of,
    }


# ============================================================================ overview, services, map
@app.get("/api/overview")
def overview():
    with session_scope() as db:
        services = [{**ser_service(s), "health": service_health(db, s)} for s in db.scalars(select(Service).order_by(Service.id))]
        active = [ser_incident(i) for i in db.scalars(select(Incident).where(Incident.status != "resolved")
                                                       .order_by(Incident.opened_at.desc()))]
        recent_resolved = [ser_incident(i) for i in db.scalars(select(Incident).where(Incident.status == "resolved")
                                                                .order_by(Incident.resolved_at.desc()).limit(5))]
        deps = [ser_dep(d) for d in db.scalars(select(Deployment).order_by(Deployment.created_at.desc()).limit(12))]
    return {"services": services, "active_incidents": active, "recent_resolved": recent_resolved,
            "recent_deployments": deps, "connections": connections()}


@app.get("/api/services")
def services():
    with session_scope() as db:
        return [{**ser_service(s), "health": service_health(db, s)} for s in db.scalars(select(Service).order_by(Service.id))]


@app.get("/api/service-map")
def service_map(incident_id: int | None = None):
    with session_scope() as db:
        svcs = list(db.scalars(select(Service).order_by(Service.id)))
        nodes = [{**ser_service(s), "health": service_health(db, s)} for s in svcs]
        edges = [{"from": l.source_service_id, "to": l.target_service_id, "via": l.via, "origin": l.origin}
                 for l in db.scalars(select(ServiceLink))]
        inc = db.get(Incident, incident_id) if incident_id else db.scalar(
            select(Incident).where(Incident.status != "resolved").order_by(Incident.opened_at.desc()))
        path = None
        if inc:
            inv = db.scalar(select(Investigation).where(Investigation.incident_id == inc.id, Investigation.status == "done")
                            .order_by(Investigation.id.desc()))
            result = (inv.result or {}) if inv else {}
            path = {"incident_id": inc.id, "symptom": inc.service_id, "cause": result.get("cause_service"),
                    "cause_deployment": result.get("cause_deployment"), "status": result.get("status")}
        repos = sorted({s.repo for s in svcs if s.repo})
    return {"nodes": nodes, "edges": edges, "path": path, "repos": repos}


# ============================================================================ deployments
@app.get("/api/deployments")
def deployments(service: str | None = None, provider: str | None = None, status: str | None = None,
                hours: int = 48, limit: int = 200):
    with session_scope() as db:
        q = select(Deployment).where(Deployment.created_at >= utcnow() - timedelta(hours=hours))
        if service:
            q = q.where(Deployment.service_id == service)
        if provider:
            q = q.where(Deployment.provider == provider)
        if status:
            q = q.where(Deployment.status == status)
        return [ser_dep(d) for d in db.scalars(q.order_by(Deployment.created_at.desc()).limit(min(limit, 500)))]


@app.get("/api/timeline")
def timeline(hours: int = 48, service: str | None = None, provider: str | None = None, status: str | None = None):
    deps = deployments(service, provider, status, hours)
    with session_scope() as db:
        q = select(Incident).where(Incident.opened_at >= utcnow() - timedelta(hours=hours))
        incs = []
        for i in db.scalars(q.order_by(Incident.opened_at.desc())):
            inv = db.scalar(select(Investigation).where(Investigation.incident_id == i.id, Investigation.status == "done")
                            .order_by(Investigation.id.desc()))
            incs.append({**ser_incident(i), "cause_deployment": (inv.result or {}).get("cause_deployment") if inv else None,
                         "cause_status": (inv.result or {}).get("status") if inv else None})
    return {"deployments": deps, "incidents": incs}


def _get_dep(db, dep_id: str) -> Deployment:
    d = db.get(Deployment, dep_id)
    if not d:
        raise HTTPException(404, f"deployment {dep_id} not found")
    return d


@app.get("/api/deployments/{dep_id}")
def deployment_detail(dep_id: str):
    with session_scope() as db:
        d = _get_dep(db, dep_id)
        svc = db.get(Service, d.service_id)
        prev = previous_good(db, d)
        incs = [ser_incident(i) for i in db.scalars(select(Incident).where(Incident.deployment_id == d.id))]
        causes = []
        for inv in db.scalars(select(Investigation).where(Investigation.status == "done")):
            if (inv.result or {}).get("cause_deployment") == d.id:
                causes.append({"incident_id": inv.incident_id, "status": inv.result.get("status")})
        stages = [{"name": "queued", "at": iso(d.created_at)}, {"name": "building", "at": iso(d.started_at)},
                  {"name": d.status, "at": iso(d.finished_at)}]
        return {"deployment": ser_dep(d), "full_commit_message": d.commit_message, "service": ser_service(svc),
                "previous_good": ser_dep(prev) if prev else None, "incidents": incs, "cause_of": causes,
                "stages": stages, "raw": d.raw, "logs_cached": d.logs_text is not None}


@app.get("/api/deployments/{dep_id}/logs")
def deployment_logs(dep_id: str, q: str | None = None, refresh: bool = False):
    with session_scope() as db:
        d = _get_dep(db, dep_id)
        if refresh:
            d.logs_fetched_at = None
        try:
            text = fetch_logs(db, d)
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(502, f"could not fetch logs from {d.provider}: {exc}") from exc
    lines = [{"n": i + 1, "text": t} for i, t in enumerate(text.splitlines())]
    if q:
        lines = [l for l in lines if q.lower() in l["text"].lower()]
    return {"deployment": dep_id, "lines": lines, "redacted": True}


@app.get("/api/deployments/{dep_id}/compare")
def deployment_compare(dep_id: str, base: str | None = None):
    with session_scope() as db:
        d = _get_dep(db, dep_id)
        b = db.get(Deployment, base) if base else previous_good(db, d)
        if not b:
            return {"head": ser_dep(d), "base": None, "commits": [], "files": [], "note": "no earlier good deployment"}
        head_sha, base_sha, head, basej = d.commit_sha, b.commit_sha, ser_dep(d), ser_dep(b)
        root = (db.get(Service, d.service_id).root_dir or "").strip("/")
    src = get_registry().source
    if not src:
        raise HTTPException(503, "no source connector configured")
    try:
        cmp = src.compare(base_sha, head_sha)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(502, f"could not compare commits: {exc}") from exc
    files = [f for f in cmp["files"] if not root or f["filename"].startswith(root + "/")]
    return {"head": head, "base": basej, "commits": cmp["commits"], "files": files, "root_dir": root or None,
            "files_outside_root": len(cmp["files"]) - len(files)}


# ============================================================================ incidents
@app.get("/api/incidents")
def incidents(status: str | None = None, limit: int = 100):
    with session_scope() as db:
        q = select(Incident)
        if status == "active":
            q = q.where(Incident.status != "resolved")
        elif status:
            q = q.where(Incident.status == status)
        out = []
        for i in db.scalars(q.order_by(Incident.opened_at.desc()).limit(limit)):
            inv = db.scalar(select(Investigation).where(Investigation.incident_id == i.id).order_by(Investigation.id.desc()))
            out.append({**ser_incident(i), "investigation": {"status": inv.status, "engine": inv.engine,
                                                             "result_status": (inv.result or {}).get("status")} if inv else None})
        return out


@app.get("/api/incidents/{inc_id}")
def incident_detail(inc_id: int):
    with session_scope() as db:
        inc = db.get(Incident, inc_id)
        if not inc:
            raise HTTPException(404, f"incident {inc_id} not found")
        events = list(db.scalars(select(ErrorEvent).where(ErrorEvent.incident_id == inc_id)
                                 .order_by(ErrorEvent.received_at.desc()).limit(30)))
        traffic_kinds = dict(db.execute(select(ErrorEvent.traffic, func.count()).where(ErrorEvent.incident_id == inc_id)
                                        .group_by(ErrorEvent.traffic)).all())
        invs = []
        for inv in db.scalars(select(Investigation).where(Investigation.incident_id == inc_id).order_by(Investigation.id.desc())):
            steps = [{"seq": s.seq, "kind": s.kind, "tool": s.tool, "args": s.args, "summary": s.summary,
                      "output": s.output, "duration_ms": s.duration_ms, "at": iso(s.at)}
                     for s in db.scalars(select(InvestigationStep).where(InvestigationStep.investigation_id == inv.id)
                                         .order_by(InvestigationStep.seq))]
            ev = [{"id": e.id, "type": e.type, "ref": e.ref, "quote": e.quote, "why": e.why, "verified": e.verified,
                   "supports_cause": e.supports_cause, "verify_note": e.verify_note}
                  for e in db.scalars(select(Evidence).where(Evidence.investigation_id == inv.id))]
            invs.append({"id": inv.id, "status": inv.status, "engine": inv.engine, "fallback_reason": inv.fallback_reason,
                         "result": inv.result, "raw_result": inv.raw_result, "verification": inv.verification,
                         "error": inv.error, "usage": inv.usage, "created_at": iso(inv.created_at),
                         "started_at": iso(inv.started_at), "finished_at": iso(inv.finished_at),
                         "steps": steps, "evidence": ev})
        acts = [ser_action(a) for a in db.scalars(select(Action).where(Action.incident_id == inc_id).order_by(Action.id))]
        act_ids = [str(a["id"]) for a in acts]
        audit_rows = db.scalars(select(AuditLog).where(or_(
            (AuditLog.entity_type == "incident") & (AuditLog.entity_id == str(inc_id)),
            (AuditLog.entity_type == "action") & (AuditLog.entity_id.in_(act_ids or ["-"])),
            (AuditLog.entity_type == "investigation") & (AuditLog.entity_id.in_([str(i["id"]) for i in invs] or ["-"]))))
            .order_by(AuditLog.at))
        audit = [{"at": iso(a.at), "actor": a.actor, "action": a.action, "entity": f"{a.entity_type}:{a.entity_id}",
                  "detail": a.detail} for a in audit_rows]
        affected = {inc.service_id}
        if invs and invs[0]["result"]:
            affected |= set(invs[0]["result"].get("affected_services") or [])
            affected.add(invs[0]["result"].get("cause_service"))
        health = {}
        for sid in sorted(a for a in affected if a):
            svc = db.get(Service, sid)
            if svc:
                health[sid] = {**ser_service(svc), "health": service_health(db, svc)}
        return {
            "incident": ser_incident(inc),
            "events": [{"id": e.id, "message": e.message, "stack": e.stack, "page": e.page, "release": e.release,
                        "traffic": e.traffic, "recent_calls": e.recent_calls, "top_frame": e.top_frame,
                        "received_at": iso(e.received_at)} for e in events],
            "traffic_kinds": traffic_kinds, "investigations": invs, "actions": acts, "audit": audit,
            "services": health,
        }


@app.post("/api/incidents/{inc_id}/reinvestigate")
def incident_reinvestigate(inc_id: int):
    try:
        inv_id = reinvestigate(inc_id)
    except KeyError:
        raise HTTPException(404, f"incident {inc_id} not found") from None
    return {"investigation_id": inv_id}


# ============================================================================ actions
class ApproveBody(BaseModel):
    target_hash: str = Field(min_length=64, max_length=64)


@app.post("/api/actions/{action_id}/approve")
def action_approve(action_id: int, body: ApproveBody):
    try:
        a = actions_mod.approve(action_id, body.target_hash)
    except KeyError:
        raise HTTPException(404, f"action {action_id} not found") from None
    return {"id": a.id, "status": "approved"}


@app.post("/api/actions/{action_id}/reject")
def action_reject(action_id: int):
    try:
        a = actions_mod.reject(action_id)
    except KeyError:
        raise HTTPException(404, f"action {action_id} not found") from None
    return {"id": a.id, "status": "rejected"}


# ============================================================================ browser error intake
class CallIn(BaseModel):
    method: str = Field(max_length=10)
    path: str = Field(max_length=300)
    status: int = Field(ge=0, le=999)
    host: str = Field(max_length=200)
    at: str | None = Field(default=None, max_length=40)


class BrowserErrorIn(BaseModel):
    message: str = Field(min_length=1, max_length=500)
    stack: str = Field(default="", max_length=4000)
    page: str | None = Field(default=None, max_length=300)
    release: str | None = Field(default=None, max_length=64)
    service: str | None = Field(default=None, max_length=100)
    kind: str | None = Field(default=None, max_length=40)
    traffic: Literal["generated", "real"] = "real"
    recent_calls: list[CallIn] = Field(default_factory=list, max_length=10)
    occurred_at: str | None = Field(default=None, max_length=40)


@app.post("/api/intake/browser-errors", status_code=202)
async def intake(request: Request):
    limit = get_settings().max_intake_bytes
    if int(request.headers.get("content-length") or 0) > limit:
        raise HTTPException(413, f"payload larger than {limit} bytes")
    body = b""
    async for chunk in request.stream():
        body += chunk
        if len(body) > limit:
            raise HTTPException(413, f"payload larger than {limit} bytes")
    try:
        payload = BrowserErrorIn.model_validate_json(body)
    except ValidationError as exc:
        raise HTTPException(422, {"error": "invalid browser error payload",
                                  "fields": [{"loc": e["loc"], "msg": e["msg"]} for e in exc.errors()[:10]]}) from None
    return await asyncio.to_thread(ingest_browser_error, payload.model_dump())


# ============================================================================ connections, ask
@app.get("/api/connections")
def connections():
    s = get_settings()
    reg = get_registry()
    keys = {"vercel": bool(s.vercel_token), "render": bool(s.render_api_key), "github": bool(s.github_token)}
    modes = {"vercel": s.vercel_mode, "render": s.render_mode, "github": s.github_mode}
    out = []
    for name in ("vercel", "render", "github"):
        st = connection_status.get(name, {})
        if name == "github":
            st = connection_status.get("github") or {"ok": reg.source is not None, "error": reg.problems.get("github")}
        out.append({"provider": name, "mode": modes[name], "key_present": keys[name],
                    "ok": st.get("ok"), "error": st.get("error") or reg.problems.get(name), "checked_at": st.get("checked_at"),
                    "writes": "allowed (local simulator)" if modes[name] == "sim" else
                    ("allowed" if s.allow_real_actions else "disabled (ALLOW_REAL_ACTIONS=false)")})
    return {"providers": out, "llm": {"configured": bool(s.llm_api_key), "model": s.llm_model,
                                      "engine": "llm" if s.llm_api_key else "rules"},
            "allow_real_actions": s.allow_real_actions, "simulated": s.any_sim, "sim_url": s.sim_url if s.any_sim else None}


@app.post("/api/connections/test")
def connections_test():
    reg = get_registry()
    out = {}
    for name, conn in list(reg.providers.items()) + ([("github", reg.source)] if reg.source else []):
        try:
            conn.health()
            out[name] = {"ok": True}
            if name == "github":
                connection_status["github"] = {"ok": True, "error": None, "checked_at": iso(utcnow())}
        except Exception as exc:  # noqa: BLE001
            out[name] = {"ok": False, "error": str(exc)}
            if name == "github":
                connection_status["github"] = {"ok": False, "error": str(exc), "checked_at": iso(utcnow())}
    return out


class AskBody(BaseModel):
    question: str = Field(min_length=3, max_length=500)


@app.get("/api/ask/questions")
def ask_questions():
    return {"fixed": FIXED_QUESTIONS, "llm": bool(get_settings().llm_api_key)}


@app.post("/api/ask")
async def ask(body: AskBody):
    return await asyncio.to_thread(answer_question, body.question)


# ============================================================================ demo controls (simulator only)
def _sim() -> str:
    s = get_settings()
    if not s.any_sim:
        raise HTTPException(400, "demo controls are only available when a provider runs in sim mode")
    return s.sim_url


demo_state = {"resetting": False, "message": None}


@app.get("/api/demo/status")
def demo_status():
    try:
        sim = httpx.get(f"{_sim()}/sim/status", timeout=5).json()
    except httpx.HTTPError as exc:
        return {"simulator": None, "error": f"simulator not reachable: {exc}", "deployiq": demo_state}
    return {"simulator": sim, "deployiq": demo_state}


@app.post("/api/demo/scenarios/{scenario_id}")
def demo_scenario(scenario_id: str):
    res = httpx.post(f"{_sim()}/sim/scenarios/{scenario_id}", timeout=10)
    if res.status_code >= 400:
        detail = res.json().get("detail", {})
        raise HTTPException(res.status_code, detail.get("message") if isinstance(detail, dict) else str(detail))
    return res.json()


class TrafficBody(BaseModel):
    sessions: int = Field(default=3, ge=1, le=20)


@app.post("/api/demo/traffic")
def demo_traffic(body: TrafficBody):
    res = httpx.post(f"{_sim()}/sim/traffic", json={"sessions": body.sessions, "reason": "demo controls"}, timeout=180)
    res.raise_for_status()
    return res.json()


class EnvBody(BaseModel):
    service: str = Field(max_length=100)
    name: str = Field(pattern=r"^[A-Z][A-Z0-9_]{1,80}$")
    value: str = Field(min_length=1, max_length=500)


@app.post("/api/demo/env")
def demo_env(body: EnvBody):
    """Stand-in for the provider dashboard: set a variable on a simulated Render service.
    The value goes straight to the simulator; DeployIQ never stores or logs it."""
    with session_scope() as db:
        svc = db.get(Service, body.service)
        if not svc or svc.provider != "render" or get_settings().render_mode != "sim":
            raise HTTPException(400, "only simulated Render services can be changed here")
        sid = svc.provider_service_id
    res = httpx.put(f"{_sim()}/render/v1/services/{sid}/env-vars/{body.name}", json={"value": body.value},
                    headers={"Authorization": "Bearer sim-token"}, timeout=10)
    res.raise_for_status()
    with session_scope() as db:
        from .audit import audit
        audit(db, "user", "demo.env_var_set", "service", body.service, name=body.name)
    return {"ok": True, "service": body.service, "name": body.name}


@app.post("/api/demo/reset", status_code=202)
async def demo_reset():
    sim_url = _sim()
    if demo_state["resetting"]:
        return {"status": "already resetting"}
    demo_state.update(resetting=True, message="Resetting")
    bus.publish("demo", demo_state)

    async def run():
        try:
            worker.paused = True
            for _ in range(120):
                if not worker.running:
                    break
                await asyncio.sleep(0.5)
            await asyncio.to_thread(clear_data)
            async with httpx.AsyncClient(timeout=180) as client:
                res = await client.post(f"{sim_url}/sim/reset", params={"wait": "true"})
                res.raise_for_status()
            await asyncio.to_thread(clear_data)
            demo_state["message"] = "Reset complete"
        except Exception as exc:  # noqa: BLE001
            demo_state["message"] = f"Reset failed: {exc}"
        finally:
            demo_state["resetting"] = False
            worker.paused = False
            bus.publish("demo", demo_state)
            bus.publish("reset", {})

    asyncio.create_task(run())
    return {"status": "started"}


def clear_data() -> None:
    with session_scope() as db:
        for model in (Evidence, InvestigationStep, Action, ErrorEvent, Investigation, Incident, AuditLog, ServiceLink,
                      Deployment, Service):
            db.execute(delete(model))
    from .ingest import _commit_cache
    _commit_cache.clear()


# ============================================================================ events
@app.get("/api/events")
async def events(request: Request):
    q = bus.subscribe()

    async def stream():
        try:
            yield "event: hello\ndata: {}\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    msg = await asyncio.wait_for(q.get(), timeout=15)
                    yield f"data: {msg}\n\n"
                except asyncio.TimeoutError:
                    yield ": keep-alive\n\n"
        finally:
            bus.unsubscribe(q)

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/api/health")
def health():
    return {"ok": True, "worker_paused": worker.paused}


@app.post("/api/poll")
def poll_now():
    return {"changes": poll_once()}
