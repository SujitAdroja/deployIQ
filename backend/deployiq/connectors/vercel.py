"""Vercel REST API connector (polling; no webhooks)."""
from __future__ import annotations

import logging

from .base import LogLine, NDeployment, NService, ProviderConnector
from .http import ProviderHTTP
from .util import from_ms

log = logging.getLogger("deployiq.vercel")

# Vercel deployment states -> normalised. READY is resolved to live/superseded using the
# project's current production target.
STATE_MAP = {
    "QUEUED": "queued", "INITIALIZING": "building", "BUILDING": "building",
    "READY": "live", "ERROR": "failed", "CANCELED": "cancelled",
}


def normalise_state(state: str | None, is_current_production: bool) -> str:
    st = (state or "").upper()
    norm = STATE_MAP.get(st)
    if norm is None:
        log.warning("unknown Vercel state %r; treating as in progress", state)
        return "building"
    if norm == "live" and not is_current_production:
        return "superseded"
    return norm


class VercelConnector(ProviderConnector):
    provider = "vercel"

    def __init__(self, token: str, team_id: str | None = None, project_ids: list[str] | None = None,
                 base_url: str = "https://api.vercel.com", mode: str = "real", transport=None, sleep=None):
        self.mode = mode
        self.team_id = team_id
        self.project_ids = [p for p in (project_ids or []) if p]
        kw = {"transport": transport}
        if sleep:
            kw["sleep"] = sleep
        self.http = ProviderHTTP("vercel", base_url, {"Authorization": f"Bearer {token}"}, **kw)
        self._production: dict[str, str | None] = {}

    def _params(self, **extra) -> dict:
        p = {k: v for k, v in extra.items() if v is not None}
        if self.team_id:
            p["teamId"] = self.team_id
        return p

    def health(self) -> dict:
        self.http.get("/v9/projects", params=self._params(limit=1))
        return {"ok": True}

    def _service(self, p: dict) -> NService:
        target = (p.get("targets") or {}).get("production") or {}
        self._production[p["id"]] = target.get("id")
        link = p.get("link") or {}
        alias = (target.get("alias") or [None])[0]
        url = (p.get("simulator") or {}).get("publicUrl") or (f"https://{alias}" if alias else None)
        return NService(
            provider="vercel", provider_service_id=p["id"], name=p.get("name", p["id"]), url=url,
            repo=f"{link.get('org')}/{link.get('repo')}" if link.get("repo") else None,
            root_dir=p.get("rootDirectory"), auto_deploy=None, raw=p,
        )

    def list_services(self) -> list[NService]:
        if self.project_ids:
            return [self._service(self.http.get(f"/v9/projects/{pid}", params=self._params()).json())
                    for pid in self.project_ids]
        data = self.http.get("/v9/projects", params=self._params(limit=100)).json()
        return [self._service(p) for p in data.get("projects", [])]

    def normalise(self, d: dict, project_id: str) -> NDeployment:
        state = d.get("state") or d.get("readyState")
        meta = d.get("meta") or {}
        created = from_ms(d.get("created") or d.get("createdAt"))
        started = from_ms(d.get("buildingAt")) or created
        norm = normalise_state(state, self._production.get(project_id) == d.get("uid"))
        finished = from_ms(d.get("ready")) if norm in {"live", "superseded"} else None
        return NDeployment(
            provider="vercel", provider_service_id=project_id, provider_deployment_id=d["uid"],
            status=norm, provider_status=str(state), environment=d.get("target") or "preview",
            commit_sha=meta.get("githubCommitSha"), commit_message=meta.get("githubCommitMessage"),
            author=meta.get("githubCommitAuthorName") or (d.get("creator") or {}).get("username"),
            trigger="git" if d.get("source") == "git" else d.get("source"),
            created_at=created, started_at=started, finished_at=finished, raw=d,
        )

    def list_deployments(self, service: NService, limit: int = 20) -> list[NDeployment]:
        out: list[NDeployment] = []
        until = None
        while len(out) < limit:
            data = self.http.get("/v6/deployments", params=self._params(
                projectId=service.provider_service_id, limit=min(100, limit - len(out)), until=until)).json()
            out += [self.normalise(d, service.provider_service_id) for d in data.get("deployments", [])]
            until = (data.get("pagination") or {}).get("next")
            if not until:
                break
        return out[:limit]

    def get_logs(self, service: NService, deployment: NDeployment) -> list[LogLine]:
        events = self.http.get(f"/v3/deployments/{deployment.provider_deployment_id}/events",
                               params=self._params(builds=1, limit=-1)).json()
        lines = []
        for e in events if isinstance(events, list) else []:
            payload = e.get("payload") or {}
            text = payload.get("text", e.get("text"))
            if text is None:
                continue
            lines.append(LogLine(ts=from_ms(e.get("created") or payload.get("date")),
                                 level="error" if e.get("type") == "stderr" else "info",
                                 stream=(payload.get("info") or {}).get("type", "build"), message=str(text)))
        return lines

    def list_env_var_names(self, service: NService) -> list[str]:
        data = self.http.get(f"/v9/projects/{service.provider_service_id}/env", params=self._params()).json()
        # Values are dropped here and never leave the connector.
        return sorted({e["key"] for e in data.get("envs", []) if "key" in e})

    def rollback(self, service: NService, target_deployment_id: str) -> dict:
        self.guard_write("roll back a Vercel project")
        self.http.request("POST", f"/v1/projects/{service.provider_service_id}/rollback/{target_deployment_id}",
                          params=self._params())
        return {"requested": True, "note": "Vercel instant rollback: production now points at the older deployment. "
                                           "Vercel stops promoting new deployments automatically until one is promoted."}
