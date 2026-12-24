"""Polls every provider and upserts services and deployments. Idempotent; one failing provider
does not stop the others."""
from __future__ import annotations

import logging
import re
import threading
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import get_settings
from .connectors.base import NDeployment, NService, ProviderError
from .connectors.registry import get_registry
from .db import session_scope, utcnow
from .events import bus
from .models import Deployment, Project, Service, ServiceLink
from .redact import redact, redact_text

log = logging.getLogger("deployiq.ingest")

connection_status: dict[str, dict] = {}
_commit_cache: dict[str, dict] = {}
_poll_lock = threading.Lock()
KIND = {"vercel": "frontend", "render": "backend"}
RECENT_FAILURE_WINDOW = timedelta(minutes=15)


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "service"


def ensure_project(db: Session) -> Project:
    s = get_settings()
    p = db.get(Project, s.project_name)
    if not p:
        p = Project(id=s.project_name, name=s.project_name)
        db.add(p)
        db.flush()
    return p


def upsert_service(db: Session, ns: NService) -> Service:
    row = db.scalar(select(Service).where(Service.provider == ns.provider,
                                          Service.provider_service_id == ns.provider_service_id))
    if row is None:
        sid = slug(ns.name)
        if db.get(Service, sid):
            sid = f"{sid}-{ns.provider}"
        row = Service(id=sid, project_id=get_settings().project_name, provider=ns.provider,
                      provider_service_id=ns.provider_service_id, name=ns.name, kind=KIND.get(ns.provider, "service"))
        db.add(row)
    row.name = ns.name
    row.url = ns.url
    row.repo = ns.repo
    row.root_dir = ns.root_dir
    if ns.auto_deploy is not None:
        row.auto_deploy = ns.auto_deploy
    row.raw = redact(_drop_env(ns.raw))
    db.flush()
    return row


def _drop_env(raw: dict) -> dict:
    return {k: v for k, v in (raw or {}).items() if k.lower() not in {"env", "envs", "envvars", "env_vars"}}


def nservice(row: Service) -> NService:
    return NService(provider=row.provider, provider_service_id=row.provider_service_id, name=row.name,
                    url=row.url, repo=row.repo, root_dir=row.root_dir, auto_deploy=row.auto_deploy, raw=row.raw or {})


def ndeployment(row: Deployment, svc: Service) -> NDeployment:
    return NDeployment(provider=row.provider, provider_service_id=svc.provider_service_id,
                       provider_deployment_id=row.provider_deployment_id, status=row.status,
                       provider_status=row.provider_status, commit_sha=row.commit_sha,
                       created_at=row.created_at, started_at=row.started_at, finished_at=row.finished_at)


def _enrich(nd: NDeployment) -> None:
    if nd.author and nd.commit_message or not nd.commit_sha:
        return
    reg = get_registry()
    if not reg.source:
        return
    info = _commit_cache.get(nd.commit_sha)
    if info is None:
        try:
            c = reg.source.get_commit(nd.commit_sha)
            info = {"author": c.get("author"), "message": c.get("message")}
        except Exception:  # noqa: BLE001 - enrichment is best effort
            info = {}
        _commit_cache[nd.commit_sha] = info
    nd.author = nd.author or info.get("author")
    nd.commit_message = nd.commit_message or info.get("message")


def upsert_deployment(db: Session, svc: Service, nd: NDeployment) -> tuple[Deployment, str | None, bool]:
    """Returns (row, previous status or None if new, changed?)."""
    row = db.scalar(select(Deployment).where(Deployment.provider == nd.provider,
                                             Deployment.provider_deployment_id == nd.provider_deployment_id))
    is_new = row is None
    if is_new:
        _enrich(nd)
        row = Deployment(id=nd.provider_deployment_id, service_id=svc.id, provider=nd.provider,
                         provider_deployment_id=nd.provider_deployment_id, status=nd.status,
                         provider_status=nd.provider_status)
        db.add(row)
    prev = None if is_new else row.status
    before = (row.status, row.provider_status, row.finished_at)
    if not row.author or not row.commit_message:
        _enrich(nd)
    row.environment = nd.environment
    row.commit_sha = nd.commit_sha
    row.commit_message = redact_text(nd.commit_message) or row.commit_message
    row.author = nd.author or row.author
    row.status = nd.status
    row.provider_status = nd.provider_status
    row.trigger = nd.trigger
    row.created_at = nd.created_at
    row.started_at = nd.started_at
    row.finished_at = nd.finished_at
    if nd.started_at and nd.finished_at:
        row.duration_s = round((nd.finished_at - nd.started_at).total_seconds(), 1)
    row.raw = redact(nd.raw)
    changed = is_new or before != (row.status, row.provider_status, row.finished_at)
    return row, prev, changed


def seed_config_links(db: Session) -> None:
    """Links declared in SERVICE_LINKS-style config (default for the demo: shop-web -> shop-api)."""
    for pair in get_settings_links():
        src, dst = pair
        if db.get(Service, src) and db.get(Service, dst):
            link = db.scalar(select(ServiceLink).where(ServiceLink.source_service_id == src,
                                                       ServiceLink.target_service_id == dst))
            if not link:
                db.add(ServiceLink(source_service_id=src, target_service_id=dst, origin="config", via=None))


def get_settings_links() -> list[tuple[str, str]]:
    import os
    raw = os.environ.get("SERVICE_LINKS", "shop-web->shop-api")
    out = []
    for item in raw.split(","):
        if "->" in item:
            a, b = item.split("->", 1)
            out.append((a.strip(), b.strip()))
    return out


_last_source_check = 0.0


def _check_source(reg) -> None:
    """The source connector is not polled for deployments, so check its health once a minute."""
    global _last_source_check
    import time
    if not reg.source or time.monotonic() - _last_source_check < 60:
        return
    _last_source_check = time.monotonic()
    try:
        reg.source.health()
        connection_status["github"] = {"ok": True, "error": None, "checked_at": utcnow().isoformat() + "Z",
                                       "mode": reg.source.mode}
    except Exception as exc:  # noqa: BLE001
        connection_status["github"] = {"ok": False, "error": str(exc), "checked_at": utcnow().isoformat() + "Z",
                                       "mode": reg.source.mode}


def poll_once() -> list[dict]:
    """One ingestion pass. Returns change records (also published as events)."""
    if not _poll_lock.acquire(blocking=False):
        return []
    changes: list[dict] = []
    newly_failed: list[str] = []
    try:
        reg = get_registry()
        for name, problem in reg.problems.items():
            connection_status[name] = {"ok": False, "error": problem, "checked_at": utcnow().isoformat() + "Z"}
        for name, conn in reg.providers.items():
            try:
                with session_scope() as db:
                    ensure_project(db)
                    for ns in conn.list_services():
                        svc = upsert_service(db, ns)
                        for nd in conn.list_deployments(ns, limit=20):
                            row, prev, changed = upsert_deployment(db, svc, nd)
                            if changed:
                                changes.append({"id": row.id, "service_id": svc.id, "status": row.status,
                                                "previous": prev, "provider": name})
                                recent = row.finished_at and utcnow() - row.finished_at < RECENT_FAILURE_WINDOW
                                if row.status == "failed" and prev != "failed" and recent:
                                    newly_failed.append(row.id)
                    seed_config_links(db)
                connection_status[name] = {"ok": True, "error": None, "checked_at": utcnow().isoformat() + "Z",
                                           "mode": conn.mode}
            except ProviderError as exc:
                log.warning("poll %s failed: %s", name, exc)
                connection_status[name] = {"ok": False, "error": str(exc), "checked_at": utcnow().isoformat() + "Z",
                                           "mode": conn.mode}
            except Exception as exc:  # noqa: BLE001 - isolate providers from each other
                log.exception("poll %s crashed", name)
                connection_status[name] = {"ok": False, "error": f"{exc.__class__.__name__}: {exc}",
                                           "checked_at": utcnow().isoformat() + "Z", "mode": conn.mode}
        _check_source(reg)
    finally:
        _poll_lock.release()
    for ch in changes:
        bus.publish("deployment", ch)
    if newly_failed:
        from .detection import on_failed_deployment
        for dep_id in newly_failed:
            on_failed_deployment(dep_id)
    return changes
