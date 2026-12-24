"""Settings, read from the environment and from the project's .env file."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]
RUNTIME = ROOT / "runtime"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=str(ROOT / ".env"), extra="ignore")

    database_url: str = f"sqlite:///{RUNTIME / 'deployiq.db'}"
    backend_port: int = 8000
    frontend_port: int = 5173
    sim_url: str = "http://127.0.0.1:9000"
    shop_web_port: int = 9101
    project_name: str = "shop"

    vercel_mode: Literal["sim", "real"] = "sim"
    render_mode: Literal["sim", "real"] = "sim"
    github_mode: Literal["sim", "real"] = "sim"
    allow_real_actions: bool = False

    vercel_token: str | None = None
    vercel_team_id: str | None = None
    vercel_project_ids: str = ""          # comma-separated; empty = all projects visible to the token
    render_api_key: str | None = None
    render_owner_id: str | None = None
    render_service_ids: str = ""          # comma-separated; empty = all services in the workspace
    github_token: str | None = None
    github_repo: str = "trailhead/shop"   # owner/name

    llm_api_key: str | None = None
    llm_model: str = "claude-opus-5-5"
    llm_base_url: str = "https://api.anthropic.com"
    llm_max_steps: int = 12
    llm_max_tokens: int = 2000
    llm_timeout_s: float = 90.0

    poll_interval_s: float = 2.0
    error_burst_count: int = 3
    error_burst_window_s: int = 60
    candidate_window_min: int = 30
    max_intake_bytes: int = 16_384
    check_url: str | None = None  # real mode: URL a verification check should GET (sim uses browser traffic)

    extra_cors_origins: str = Field(default="")

    @property
    def any_sim(self) -> bool:
        return "sim" in (self.vercel_mode, self.render_mode, self.github_mode)

    @property
    def cors_origins(self) -> list[str]:
        base = [f"http://127.0.0.1:{self.frontend_port}", f"http://localhost:{self.frontend_port}",
                f"http://127.0.0.1:{self.shop_web_port}"]
        return base + [o.strip() for o in self.extra_cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
