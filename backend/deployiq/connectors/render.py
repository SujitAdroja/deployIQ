"""Render REST API connector (polling; Render webhooks need a paid plan)."""
from __future__ import annotations

import logging
from datetime import timedelta

from ..db import utcnow
from .base import LogLine, NDeployment, NService, ProviderConnector
from .http import ProviderHTTP
from .util import from_iso, to_iso

log = logging.getLogger("deployiq.render")

STATUS_MAP = {
    "created": "queued", "queued": "queued",
    "build_in_progress": "building", "update_in_progress": "building", "pre_deploy_in_progress": "building",
    "live": "live", "deactivated": "superseded",
    "build_failed": "failed", "update_failed": "failed", "pre_deploy_failed": "failed",
    "canceled": "cancelled",
}
MAX_LOG_LINES = 1000


def normalise_status(status: str | None) -> str:
    norm = STATUS_MAP.get((status or "").lower())
    if norm is None:
        log.warning("unknown Render deploy status %r; treating as in progress", status)
        return "building"
    return norm


class RenderConnector(ProviderConnector):
    provider = "render"

    def __init__(self, api_key: str, owner_id: str | None, service_ids: list[str] | None = None,
                 base_url: str = "https://api.render.com/v1", mode: str = "real", transport=None, sleep=None):
        self.mode = mode
        self.owner_id = owner_id
        self.service_ids = [s for s in (service_ids or []) if s]
        kw = {"transport": transport}
        if sleep:
            kw["sleep"] = sleep
        self.http = ProviderHTTP("render", base_url, {"Authorization": f"Bearer {api_key}", "Accept": "application/json"}, **kw)

    def health(self) -> dict:
        self.http.get("/services", params={"limit": 1})
        return {"ok": True}

    def _service(self, s: dict) -> NService:
        if not self.owner_id and s.get("ownerId"):
            self.owner_id = s["ownerId"]
        repo = s.get("repo") or ""
        return NService(
            provider="render", provider_service_id=s["id"], name=s.get("name", s["id"]),
            url=(s.get("serviceDetails") or {}).get("url"),
            repo=repo.replace("https://github.com/", "") or None, root_dir=s.get("rootDir"),
            auto_deploy=(s.get("autoDeploy") == "yes"), raw=s,
        )

    def list_services(self) -> list[NService]:
        if self.service_ids:
            return [self._service(self.http.get(f"/services/{sid}").json()) for sid in self.service_ids]
        out, cursor = [], None
        while True:
            params = {"limit": 100}
            if cursor:
                params["cursor"] = cursor
            page = self.http.get("/services", params=params).json()
            out += [self._service(item["service"]) for item in page]
            if len(page) < 100:
                return out
            cursor = page[-1]["cursor"]

    def normalise(self, d: dict, service_id: str) -> NDeployment:
        commit = d.get("commit") or {}
        created = from_iso(d.get("createdAt"))
        status = normalise_status(d.get("status"))
        return NDeployment(
            provider="render", provider_service_id=service_id, provider_deployment_id=d["id"],
            status=status, provider_status=str(d.get("status")), environment="production",
            commit_sha=commit.get("id"), commit_message=commit.get("message"), author=None,
            trigger=d.get("trigger"), created_at=created, started_at=from_iso(d.get("startedAt")) or created,
            finished_at=from_iso(d.get("finishedAt")), raw=d,
        )

    def list_deployments(self, service: NService, limit: int = 20) -> list[NDeployment]:
        out, cursor = [], None
        while len(out) < limit:
            params = {"limit": min(100, limit - len(out))}
            if cursor:
                params["cursor"] = cursor
            page = self.http.get(f"/services/{service.provider_service_id}/deploys", params=params).json()
            out += [self.normalise(item["deploy"], service.provider_service_id) for item in page]
            if len(page) < params["limit"]:
                break
            cursor = page[-1]["cursor"]
        return out[:limit]

    def get_logs(self, service: NService, deployment: NDeployment) -> list[LogLine]:
        """Render logs are queried by resource and time window, so this returns everything the
        service logged between the deploy starting and shortly after it finished."""
        if not self.owner_id:
            self.list_services()
        start = (deployment.started_at or deployment.created_at or utcnow()) - timedelta(seconds=1)
        end = (deployment.finished_at + timedelta(seconds=20)) if deployment.finished_at else utcnow()
        params = {"ownerId": self.owner_id, "resource": service.provider_service_id, "direction": "forward",
                  "limit": 100, "startTime": to_iso(start), "endTime": to_iso(end)}
        lines: list[LogLine] = []
        while len(lines) < MAX_LOG_LINES:
            data = self.http.get("/logs", params=params).json()
            for item in data.get("logs", []):
                labels = {l["name"]: l["value"] for l in item.get("labels", [])}
                lines.append(LogLine(ts=from_iso(item.get("timestamp")), level=labels.get("level", "info"),
                                     stream=labels.get("type", "app"), message=item.get("message", "")))
            if not data.get("hasMore"):
                break
            params["startTime"] = data.get("nextStartTime") or params["startTime"]
            params["endTime"] = data.get("nextEndTime") or params["endTime"]
        return lines

    def list_env_var_names(self, service: NService) -> list[str]:
        names, cursor = [], None
        while True:
            params = {"limit": 100}
            if cursor:
                params["cursor"] = cursor
            page = self.http.get(f"/services/{service.provider_service_id}/env-vars", params=params).json()
            # Render returns values. They are dropped here, before storage, logs or any model call.
            names += [item["envVar"]["key"] for item in page if "envVar" in item]
            if len(page) < 100:
                return sorted(set(names))
            cursor = page[-1]["cursor"]

    def rollback(self, service: NService, target_deployment_id: str) -> dict:
        self.guard_write("roll back a Render service")
        res = self.http.request("POST", f"/services/{service.provider_service_id}/rollback",
                                json={"deployId": target_deployment_id})
        return {"requested": True, "deploy": res.json()}

    def set_auto_deploy(self, service: NService, enabled: bool) -> dict:
        self.guard_write("change Render auto-deploy")
        res = self.http.request("PATCH", f"/services/{service.provider_service_id}",
                                json={"autoDeploy": "yes" if enabled else "no"})
        return {"supported": True, "autoDeploy": res.json().get("autoDeploy")}

    def trigger_deploy(self, service: NService) -> dict:
        self.guard_write("trigger a Render deploy")
        res = self.http.request("POST", f"/services/{service.provider_service_id}/deploys", json={})
        return {"requested": True, "deploy": res.json()}
