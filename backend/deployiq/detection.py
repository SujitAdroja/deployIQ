"""Incident detection: failed deployments and bursts of similar browser errors."""
from __future__ import annotations

import hashlib
import logging
import re
import threading
from datetime import datetime, timedelta
from urllib.parse import urlparse

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .audit import audit
from .config import get_settings
from .db import session_scope, utcnow
from .events import bus
from .models import Deployment, ErrorEvent, Incident, Investigation, Service, ServiceLink
from .redact import redact_text

log = logging.getLogger("deployiq.detection")
_lock = threading.Lock()

FRAME_PATTERNS = [
    re.compile(r"^\s*at (?:(?P<fn>[^\s(]+(?: \[as [^\]]+\])?) \()?(?P<url>(?:https?|file)://[^\s)]+?):(?P<line>\d+):(?P<col>\d+)\)?\s*$"),
    re.compile(r"^\s*(?P<fn>[^@\s]*)@(?P<url>(?:https?|file)://[^\s]+?):(?P<line>\d+):(?P<col>\d+)\s*$"),
]


def parse_frames(stack: str) -> list[dict]:
    frames = []
    for line in (stack or "").splitlines():
        for pat in FRAME_PATTERNS:
            m = pat.match(line)
            if m:
                url = urlparse(m.group("url"))
                frames.append({"function": m.group("fn") or "<anonymous>", "url": m.group("url"),
                               "host": url.netloc, "path": url.path, "line": int(m.group("line")),
                               "col": int(m.group("col"))})
                break
    return frames


def normalise_message(message: str) -> str:
    msg = re.sub(r"0x[0-9a-fA-F]+", "HEX", message or "")
    msg = re.sub(r"\b[0-9a-f]{8}-[0-9a-f-]{27}\b", "UUID", msg)
    msg = re.sub(r"\d+", "N", msg)
    return msg.strip()[:300]


def fingerprint(service_id: str | None, message: str, frame: dict | None) -> str:
    where = f"{frame['function']}@{frame['path']}" if frame else ""
    raw = f"{service_id or '?'}|{normalise_message(message)}|{where}"
    return hashlib.sha1(raw.encode()).hexdigest()[:16]


def resolve_service(db: Session, frame: dict | None, name: str | None) -> Service | None:
    services = list(db.scalars(select(Service)))
    if frame:
        for s in services:
            if s.url and urlparse(s.url).netloc == frame["host"]:
                return s
    if name:
        for s in services:
            if s.name == name or s.id == name:
                return s
    return None


def _service_for_host(services: list[Service], host: str) -> Service | None:
    return next((s for s in services if s.url and urlparse(s.url).netloc == host), None)


def ingest_browser_error(payload: dict) -> dict:
    """Store one browser error, update observed links, open or update an incident."""
    s = get_settings()
    with _lock, session_scope() as db:
        message = redact_text(payload["message"]) or ""
        stack = redact_text(payload.get("stack") or "") or ""
        frames = parse_frames(stack)
        top = next((f for f in frames if not f["path"].endswith("reporter.js")), frames[0] if frames else None)
        svc = resolve_service(db, top, payload.get("service"))
        fp = fingerprint(svc.id if svc else None, message, top)
        now = utcnow()
        calls = [{"method": c["method"], "path": c["path"].split("?")[0], "status": c["status"], "host": c["host"]}
                 for c in payload.get("recent_calls", [])]
        ev = ErrorEvent(service_id=svc.id if svc else None, fingerprint=fp, message=message, stack=stack,
                        page=(payload.get("page") or "").split("?")[0] or None, release=payload.get("release"),
                        kind=payload.get("kind"), traffic=payload.get("traffic", "real"), recent_calls=calls,
                        top_frame=top, occurred_at=_parse_dt(payload.get("occurred_at")), received_at=now)
        db.add(ev)
        db.flush()
        if svc:
            _observe_links(db, svc, calls)
        incident = db.scalar(select(Incident).where(Incident.fingerprint == fp, Incident.status != "resolved"))
        opened = False
        if incident:
            ev.incident_id = incident.id
            incident.error_count += 1
            incident.last_seen_at = now
        else:
            window_start = now - timedelta(seconds=s.error_burst_window_s)
            recent = list(db.scalars(select(ErrorEvent).where(
                ErrorEvent.fingerprint == fp, ErrorEvent.received_at >= window_start, ErrorEvent.incident_id.is_(None))))
            if len(recent) >= s.error_burst_count:
                title_msg = _title_message(stack, message)
                incident = Incident(project_id=s.project_name, fingerprint=fp, kind="browser_errors",
                                    title=f"{svc.name if svc else 'browser'}: {title_msg}"[:480], status="open",
                                    impact="outage", service_id=svc.id if svc else None, error_count=len(recent),
                                    first_seen_at=min(e.received_at for e in recent), last_seen_at=now, opened_at=now)
                db.add(incident)
                db.flush()
                for e in recent:
                    e.incident_id = incident.id
                audit(db, "system", "incident.opened", "incident", incident.id, reason="error burst",
                      count=len(recent), window_s=s.error_burst_window_s, fingerprint=fp)
                _queue_investigation(db, incident)
                opened = True
        result = {"event_id": ev.id, "fingerprint": fp, "incident_id": incident.id if incident else None,
                  "opened": opened}
    bus.publish("error_event", result)
    if result["incident_id"]:
        bus.publish("incident", {"id": result["incident_id"], "opened": opened})
    return result


def _title_message(stack: str, message: str) -> str:
    first = (stack or "").splitlines()[0] if stack else ""
    return first if first.endswith(message) and len(first) < 300 else message


def _parse_dt(value) -> datetime | None:
    if not value:
        return None
    try:
        from .connectors.util import from_iso
        return from_iso(value)
    except ValueError:
        return None


def _observe_links(db: Session, svc: Service, calls: list[dict]) -> None:
    services = list(db.scalars(select(Service)))
    for c in calls:
        target = _service_for_host(services, c["host"])
        if not target or target.id == svc.id:
            continue
        link = db.scalar(select(ServiceLink).where(ServiceLink.source_service_id == svc.id,
                                                   ServiceLink.target_service_id == target.id))
        if link:
            link.last_seen = utcnow()
            link.via = link.via or c["host"]
            if link.origin == "config":
                link.origin = "config+observed"
        else:
            db.add(ServiceLink(source_service_id=svc.id, target_service_id=target.id, origin="observed", via=c["host"]))
        db.flush()


def on_failed_deployment(deployment_id: str) -> int | None:
    s = get_settings()
    with _lock, session_scope() as db:
        dep = db.get(Deployment, deployment_id)
        if not dep:
            return None
        svc = db.get(Service, dep.service_id)
        fp = f"deploy-failed:{dep.service_id}"
        incident = db.scalar(select(Incident).where(Incident.fingerprint == fp, Incident.status != "resolved"))
        if incident:
            incident.error_count += 1
            incident.last_seen_at = utcnow()
            audit(db, "system", "incident.updated", "incident", incident.id, reason="another failed deploy",
                  deployment=dep.id)
            inc_id, opened = incident.id, False
        else:
            still_serving = db.scalar(select(func.count()).select_from(Deployment).where(
                Deployment.service_id == dep.service_id, Deployment.status == "live")) or 0
            incident = Incident(project_id=s.project_name, fingerprint=fp, kind="failed_deploy",
                                title=f"{svc.name if svc else dep.service_id}: deploy {dep.id} failed ({dep.provider_status})",
                                status="open", impact="blocked_release" if still_serving else "outage",
                                service_id=dep.service_id, deployment_id=dep.id, error_count=1,
                                first_seen_at=dep.finished_at or utcnow(), last_seen_at=utcnow())
            db.add(incident)
            db.flush()
            audit(db, "system", "incident.opened", "incident", incident.id, reason="failed deployment",
                  deployment=dep.id, impact=incident.impact)
            _queue_investigation(db, incident)
            inc_id, opened = incident.id, True
    bus.publish("incident", {"id": inc_id, "opened": opened})
    return inc_id


def _queue_investigation(db: Session, incident: Incident) -> Investigation:
    inv = Investigation(incident_id=incident.id, status="queued")
    db.add(inv)
    db.flush()
    incident.status = "investigating"
    return inv
