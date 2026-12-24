"""Simulator connectors.

They talk to the local simulator, which serves Vercel-, Render- and GitHub-shaped APIs backed by
real local deploys and a real git repo. They reuse the real connectors' parsing and normalisation,
so the same code path is exercised; what differs is the base URL, the dummy token and that write
actions are always allowed (they only touch local processes and the local sample repo).
"""
from __future__ import annotations

import httpx

from .github import GitHubConnector
from .render import RenderConnector
from .vercel import VercelConnector


class SimVercelConnector(VercelConnector):
    def __init__(self, sim_url: str, **kw):
        super().__init__("sim-token", None, None, base_url=f"{sim_url}/vercel", mode="sim", **kw)


class SimRenderConnector(RenderConnector):
    def __init__(self, sim_url: str, **kw):
        super().__init__("sim-token", None, None, base_url=f"{sim_url}/render/v1", mode="sim", **kw)


class SimGitHubConnector(GitHubConnector):
    def __init__(self, sim_url: str, repo: str = "trailhead/shop", **kw):
        super().__init__("sim-token", repo, base_url=f"{sim_url}/github", mode="sim", **kw)


class SimCheck:
    """Verification check: real headless-browser checkouts against the shop, run by the simulator.
    Labelled as generated traffic."""

    name = "Browser checkout check (generated traffic, simulator)"

    def __init__(self, sim_url: str):
        self.sim_url = sim_url

    def run(self, sessions: int = 3, reason: str = "DeployIQ verification check") -> dict:
        res = httpx.post(f"{self.sim_url}/sim/traffic", json={"sessions": sessions, "reason": reason}, timeout=120)
        res.raise_for_status()
        data = res.json()
        passed = bool(data.get("ok")) and data.get("failed", 1) == 0 and data.get("passed", 0) > 0
        return {"passed": passed, "name": self.name, "sessions": data.get("sessions", []),
                "summary": f"{data.get('passed', 0)} of {len(data.get('sessions', []))} checkouts succeeded"
                if data.get("ok") else data.get("error", "check could not run")}


class UrlCheck:
    """Real-mode verification: GET CHECK_URL a few times; every response must be 2xx.
    Much weaker than a browser checkout, but it does not depend on the simulator."""

    def __init__(self, url: str):
        self.url = url
        self.name = f"HTTP check of {url}"

    def run(self, sessions: int = 3, reason: str = "DeployIQ verification check") -> dict:
        results = []
        for _ in range(sessions):
            try:
                results.append(httpx.get(self.url, timeout=10, follow_redirects=True).status_code)
            except httpx.HTTPError as exc:
                results.append(f"error: {exc.__class__.__name__}")
        ok = sum(1 for r in results if isinstance(r, int) and 200 <= r < 300)
        return {"passed": ok == sessions, "name": self.name, "sessions": [{"status": r} for r in results],
                "summary": f"{ok} of {sessions} requests returned 2xx"}
