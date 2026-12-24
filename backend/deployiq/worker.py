"""The single background task: polls providers, runs queued investigations and approved actions.
Blocking work runs in threads started from this one asyncio task."""
from __future__ import annotations

import asyncio
import logging
import time

from sqlalchemy import select

from . import actions
from .config import get_settings
from .db import session_scope
from .ingest import poll_once
from .investigation import runner
from .models import Action, Investigation

log = logging.getLogger("deployiq.worker")


class Worker:
    def __init__(self) -> None:
        self.running: dict[str, asyncio.Task] = {}
        self.last_poll = 0.0
        self.paused = False

    async def run(self) -> None:
        s = get_settings()
        while True:
            try:
                if not self.paused and time.monotonic() - self.last_poll >= s.poll_interval_s \
                        and "poll" not in self.running:
                    self.last_poll = time.monotonic()
                    self._spawn("poll", poll_once)
                if not self.paused:
                    self._dispatch()
            except Exception:  # noqa: BLE001
                log.exception("worker loop error")
            await asyncio.sleep(0.5)

    def _spawn(self, key: str, fn, *args) -> None:
        task = asyncio.create_task(asyncio.to_thread(fn, *args))
        self.running[key] = task
        task.add_done_callback(lambda t, k=key: self._done(k, t))

    def _done(self, key: str, task: asyncio.Task) -> None:
        self.running.pop(key, None)
        if not task.cancelled() and task.exception():
            log.error("job %s failed: %s", key, task.exception())

    def _dispatch(self) -> None:
        with session_scope() as db:
            inv_ids = list(db.scalars(select(Investigation.id).where(Investigation.status == "queued")))
            act_ids = list(db.scalars(select(Action.id).where(Action.status == "approved")))
        for inv_id in inv_ids:
            if f"inv:{inv_id}" not in self.running and runner.claim(inv_id):
                self._spawn(f"inv:{inv_id}", runner.run_investigation, inv_id)
        for act_id in act_ids:
            if f"act:{act_id}" not in self.running and actions.claim(act_id):
                self._spawn(f"act:{act_id}", actions.execute, act_id)

    def busy(self) -> bool:
        return any(k != "poll" for k in self.running)


worker = Worker()
