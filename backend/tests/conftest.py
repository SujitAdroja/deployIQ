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
