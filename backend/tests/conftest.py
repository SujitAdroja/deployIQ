from __future__ import annotations

import os

import pytest

os.environ.setdefault("LLM_API_KEY", "")


@pytest.fixture
def db(tmp_path, monkeypatch):
    """Fresh SQLite database and settings for one test."""
    from deployiq import config, db as dbmod
    from deployiq.connectors import registry
    from deployiq.investigation import runner
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'test.db'}")
    monkeypatch.setenv("LLM_API_KEY", "")
    config.get_settings.cache_clear()
    dbmod.init_engine()
    yield dbmod
    registry.set_registry(None)
    runner.set_llm_factory(None)
    config.get_settings.cache_clear()


@pytest.fixture
def world(db):
    """Registry with a blocked-release world, ingested into the DB."""
    from deployiq.connectors.registry import set_registry
    from deployiq.ingest import poll_once
    from fakes import FAILED_LOG, blocked_release_world
    reg, render, src = blocked_release_world(list(FAILED_LOG))
    set_registry(reg)
    poll_once()
    return reg, render, src


# ---------------------------------------------------------------- end-to-end stack
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
E2E = {"SIM_PORT": "9300", "SHOP_WEB_PORT": "9311", "SHOP_API_PORT": "9312", "SIM_INSTANCE_PORT_START": "9400",
       "BACKEND_PORT": "8100", "FRONTEND_PORT": "5273"}


def _wait(url: str, seconds: int) -> None:
    for _ in range(seconds * 2):
        try:
            if httpx.get(url, timeout=2).status_code < 500:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.5)
    raise RuntimeError(f"{url} did not come up")


@pytest.fixture(scope="session")
def e2e_stack():
    """Simulator + backend + frontend on alternate ports with their own runtime folder."""
    run = ROOT / "runtime" / "e2e"
    shutil.rmtree(run, ignore_errors=True)
    run.mkdir(parents=True)
    env = {**os.environ, **E2E, "DEPLOYIQ_RUNTIME": str(run), "SIM_URL": f"http://127.0.0.1:{E2E['SIM_PORT']}",
           "DEPLOYIQ_PUBLIC_URL": f"http://127.0.0.1:{E2E['BACKEND_PORT']}",
           "DATABASE_URL": f"sqlite:///{run / 'deployiq.db'}", "LLM_API_KEY": "",
           "VERCEL_MODE": "sim", "RENDER_MODE": "sim", "GITHUB_MODE": "sim", "ALLOW_REAL_ACTIONS": "false"}
    py = sys.executable
    logs = {n: open(run / f"{n}.log", "w") for n in ("sim", "backend", "frontend")}
    procs = [
        subprocess.Popen([py, "-m", "sim.main"], cwd=ROOT / "simulator", env=env, stdout=logs["sim"],
                         stderr=subprocess.STDOUT, start_new_session=True),
    ]
    try:
        _wait(f"http://127.0.0.1:{E2E['SIM_PORT']}/sim/health", 90)
        procs.append(subprocess.Popen([py, "-m", "uvicorn", "deployiq.main:app", "--host", "127.0.0.1", "--port", E2E["BACKEND_PORT"]],
                                      cwd=ROOT / "backend", env=env, stdout=logs["backend"], stderr=subprocess.STDOUT,
                                      start_new_session=True))
        _wait(f"http://127.0.0.1:{E2E['BACKEND_PORT']}/api/health", 60)
        procs.append(subprocess.Popen(["npx", "vite", "--host", "127.0.0.1", "--port", E2E["FRONTEND_PORT"], "--strictPort"],
                                      cwd=ROOT / "frontend", env=env, stdout=logs["frontend"], stderr=subprocess.STDOUT,
                                      start_new_session=True))
        _wait(f"http://127.0.0.1:{E2E['FRONTEND_PORT']}/", 60)
        yield {"api": f"http://127.0.0.1:{E2E['BACKEND_PORT']}", "ui": f"http://127.0.0.1:{E2E['FRONTEND_PORT']}",
               "sim": f"http://127.0.0.1:{E2E['SIM_PORT']}", "run": run}
    finally:
        for p in reversed(procs):
            try:
                os.killpg(p.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        for p in procs:
            try:
                p.wait(15)
            except subprocess.TimeoutExpired:
                os.killpg(p.pid, signal.SIGKILL)
        for f in logs.values():
            f.close()
