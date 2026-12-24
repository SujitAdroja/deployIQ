"""Connector interfaces and the normalised shapes they return."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime

NORMALISED_STATUSES = ("queued", "building", "live", "failed", "cancelled", "superseded")


class ProviderError(Exception):
    def __init__(self, provider: str, message: str, status: int | None = None):
        super().__init__(f"{provider}: {message}")
        self.provider = provider
        self.status = status
        self.message = message


class AuthError(ProviderError):
    pass


class RealActionsDisabled(ProviderError):
    pass


@dataclass
class NService:
    provider: str
    provider_service_id: str
    name: str
    url: str | None = None
    repo: str | None = None
    root_dir: str | None = None
    auto_deploy: bool | None = None
    raw: dict = field(default_factory=dict)


@dataclass
class NDeployment:
    provider: str
    provider_service_id: str
    provider_deployment_id: str
    status: str
    provider_status: str
    environment: str = "production"
    commit_sha: str | None = None
    commit_message: str | None = None
    author: str | None = None
    trigger: str | None = None
    created_at: datetime | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    raw: dict = field(default_factory=dict)


@dataclass
class LogLine:
    ts: datetime | None
    level: str
    stream: str
    message: str


class WriteGuard:
    provider = "unknown"
    mode = "sim"

    def guard_write(self, what: str) -> None:
        from ..config import get_settings
        if self.mode == "real" and not get_settings().allow_real_actions:
            raise RealActionsDisabled(self.provider, f"refused to {what}: ALLOW_REAL_ACTIONS is false")


class ProviderConnector(WriteGuard, ABC):
    """A deployment provider (Vercel, Render, ...)."""

    @abstractmethod
    def health(self) -> dict: ...

    @abstractmethod
    def list_services(self) -> list[NService]: ...

    @abstractmethod
    def list_deployments(self, service: NService, limit: int = 20) -> list[NDeployment]: ...

    @abstractmethod
    def get_logs(self, service: NService, deployment: NDeployment) -> list[LogLine]: ...

    @abstractmethod
    def list_env_var_names(self, service: NService) -> list[str]:
        """Names only. Implementations must drop values before returning."""

    @abstractmethod
    def rollback(self, service: NService, target_deployment_id: str) -> dict: ...

    def set_auto_deploy(self, service: NService, enabled: bool) -> dict:
        return {"supported": False}

    def trigger_deploy(self, service: NService) -> dict:
        raise ProviderError(self.provider, "redeploy not supported")


class SourceConnector(WriteGuard, ABC):
    provider = "github"

    @abstractmethod
    def health(self) -> dict: ...

    @abstractmethod
    def list_commits(self, ref: str = "main", limit: int = 30) -> list[dict]: ...

    @abstractmethod
    def get_commit(self, sha: str) -> dict:
        """{sha, message, author, date, parents, files: [{filename, status, patch}]}"""

    @abstractmethod
    def compare(self, base: str, head: str) -> dict:
        """{commits: [...], files: [{filename, status, patch}]}"""

    @abstractmethod
    def read_file(self, path: str, ref: str) -> str | None: ...

    @abstractmethod
    def open_pull_request(self, *, branch: str, base: str, files: dict[str, str], title: str, body: str,
                          commit_message: str) -> dict: ...

    @abstractmethod
    def get_check_runs(self, ref: str) -> list[dict]: ...
