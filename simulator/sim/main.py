"""Runs the simulator: provider APIs on :9000 and the shop's public ports :9101 (web) and :9102 (API)."""
from __future__ import annotations

import asyncio
import contextlib
import logging

import uvicorn

from .api import app, engine
from .config import HOST, SHOP_API_PORT, SHOP_WEB_PORT, SIM_PORT
from .proxy import make_proxy


class QuietServer(uvicorn.Server):
    """A uvicorn server that leaves signal handling to the main server."""

    @contextlib.contextmanager
    def capture_signals(self):
        yield


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    main_server = uvicorn.Server(uvicorn.Config(app, host=HOST, port=SIM_PORT, log_level="warning"))
    proxies = [
        QuietServer(uvicorn.Config(make_proxy(engine, "prj_trailheadweb01"), host=HOST, port=SHOP_WEB_PORT,
                                   log_level="warning", lifespan="on")),
        QuietServer(uvicorn.Config(make_proxy(engine, "srv-trailheadapi01"), host=HOST, port=SHOP_API_PORT,
                                   log_level="warning", lifespan="on")),
    ]
    proxy_tasks = [asyncio.create_task(p.serve()) for p in proxies]
    try:
        await main_server.serve()
    finally:
        for p in proxies:
            p.should_exit = True
        await asyncio.gather(*proxy_tasks, return_exceptions=True)


if __name__ == "__main__":
    asyncio.run(main())
