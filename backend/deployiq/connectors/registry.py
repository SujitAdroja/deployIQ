"""Builds connectors per provider from VERCEL_MODE / RENDER_MODE / GITHUB_MODE."""
from __future__ import annotations

from dataclasses import dataclass, field

from ..config import Settings, get_settings
from .base import ProviderConnector, SourceConnector
from .github import GitHubConnector
from .render import RenderConnector
from .sim import SimCheck, SimGitHubConnector, SimRenderConnector, SimVercelConnector, UrlCheck
from .vercel import VercelConnector


@dataclass
class Registry:
    providers: dict[str, ProviderConnector] = field(default_factory=dict)
    source: SourceConnector | None = None
    problems: dict[str, str] = field(default_factory=dict)
    check: object | None = None


def _ids(value: str) -> list[str]:
    return [v.strip() for v in value.split(",") if v.strip()]


def build_registry(s: Settings | None = None) -> Registry:
    s = s or get_settings()
    reg = Registry()
    if s.vercel_mode == "sim":
        reg.providers["vercel"] = SimVercelConnector(s.sim_url)
    elif s.vercel_token:
        reg.providers["vercel"] = VercelConnector(s.vercel_token, s.vercel_team_id, _ids(s.vercel_project_ids))
    else:
        reg.problems["vercel"] = "VERCEL_MODE=real but VERCEL_TOKEN is not set"
    if s.render_mode == "sim":
        reg.providers["render"] = SimRenderConnector(s.sim_url)
    elif s.render_api_key:
        reg.providers["render"] = RenderConnector(s.render_api_key, s.render_owner_id, _ids(s.render_service_ids))
    else:
        reg.problems["render"] = "RENDER_MODE=real but RENDER_API_KEY is not set"
    if s.github_mode == "sim":
        reg.source = SimGitHubConnector(s.sim_url)
    elif s.github_token:
        reg.source = GitHubConnector(s.github_token, s.github_repo)
    else:
        reg.problems["github"] = "GITHUB_MODE=real but GITHUB_TOKEN is not set"
    reg.check = SimCheck(s.sim_url) if s.any_sim else (UrlCheck(s.check_url) if s.check_url else None)
    return reg


_registry: Registry | None = None


def get_registry() -> Registry:
    global _registry
    if _registry is None:
        _registry = build_registry()
    return _registry


def set_registry(reg: Registry | None) -> None:
    global _registry
    _registry = reg
