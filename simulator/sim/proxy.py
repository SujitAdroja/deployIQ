"""Public traffic ports (:9101 web, :9102 API). Each forwards to the service's live instance."""
from __future__ import annotations

import httpx

HOP = {b"host", b"connection", b"keep-alive", b"transfer-encoding", b"content-length", b"content-encoding"}


def make_proxy(engine, service_id: str):
    client = httpx.AsyncClient(timeout=15.0)

    async def app(scope, receive, send):
        if scope["type"] == "lifespan":
            while True:
                msg = await receive()
                if msg["type"] == "lifespan.startup":
                    await send({"type": "lifespan.startup.complete"})
                elif msg["type"] == "lifespan.shutdown":
                    await client.aclose()
                    await send({"type": "lifespan.shutdown.complete"})
                    return
        if scope["type"] != "http":
            return
        body = b""
        while True:
            msg = await receive()
            body += msg.get("body", b"")
            if not msg.get("more_body"):
                break
        port = engine.live_port(service_id)
        if port is None:
            await _respond(send, 503, b"No live deployment for this service (simulator)\n")
            return
        url = f"http://127.0.0.1:{port}{scope['path']}"
        if scope.get("query_string"):
            url += "?" + scope["query_string"].decode()
        headers = [(k.decode(), v.decode()) for k, v in scope["headers"] if k.lower() not in HOP]
        try:
            res = await client.request(scope["method"], url, headers=headers, content=body)
        except httpx.HTTPError:
            await _respond(send, 502, b"Upstream instance unavailable (simulator)\n")
            return
        out_headers = [(k.encode(), v.encode()) for k, v in res.headers.items() if k.lower().encode() not in HOP]
        out_headers.append((b"cache-control", b"no-store"))
        await send({"type": "http.response.start", "status": res.status_code, "headers": out_headers})
        await send({"type": "http.response.body", "body": res.content})

    return app


async def _respond(send, status: int, body: bytes) -> None:
    await send({"type": "http.response.start", "status": status,
                "headers": [(b"content-type", b"text/plain"), (b"access-control-allow-origin", b"*")]})
    await send({"type": "http.response.body", "body": body})
