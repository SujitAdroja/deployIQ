"""HTTP client with timeouts, retries on 429/5xx with backoff, and clear auth errors."""
from __future__ import annotations

import logging
import time

import httpx

from .base import AuthError, ProviderError

log = logging.getLogger("deployiq.http")
RETRY_STATUSES = {429, 500, 502, 503, 504}


class ProviderHTTP:
    def __init__(self, provider: str, base_url: str, headers: dict, timeout: float = 10.0, max_retries: int = 3,
                 transport: httpx.BaseTransport | None = None, sleep=time.sleep):
        self.provider = provider
        self.client = httpx.Client(base_url=base_url, headers=headers, timeout=timeout, transport=transport)
        self.max_retries = max_retries
        self.sleep = sleep

    def request(self, method: str, path: str, **kwargs) -> httpx.Response:
        attempt = 0
        while True:
            try:
                res = self.client.request(method, path, **kwargs)
            except httpx.TimeoutException as exc:
                if attempt >= self.max_retries:
                    raise ProviderError(self.provider, f"timed out calling {path}") from exc
                self._backoff(attempt, None)
                attempt += 1
                continue
            except httpx.HTTPError as exc:
                if attempt >= self.max_retries:
                    raise ProviderError(self.provider, f"cannot reach API ({exc.__class__.__name__})") from exc
                self._backoff(attempt, None)
                attempt += 1
                continue
            if res.status_code == 401:
                raise AuthError(self.provider, "authentication failed (401): check the token", 401)
            if res.status_code == 403:
                raise AuthError(self.provider, "permission denied (403): the token lacks access to this resource", 403)
            if res.status_code in RETRY_STATUSES and attempt < self.max_retries:
                self._backoff(attempt, res.headers.get("retry-after"))
                attempt += 1
                continue
            if res.status_code >= 400:
                raise ProviderError(self.provider, f"{method} {path} returned {res.status_code}: {_short(res)}", res.status_code)
            return res

    def get(self, path: str, **kw):
        return self.request("GET", path, **kw)

    def _backoff(self, attempt: int, retry_after: str | None) -> None:
        delay = min(0.5 * (2 ** attempt), 8.0)
        if retry_after:
            try:
                delay = min(float(retry_after), 30.0)
            except ValueError:
                pass
        log.warning("%s: retrying after %.1fs", self.provider, delay)
        self.sleep(delay)


def _short(res: httpx.Response) -> str:
    try:
        body = res.json()
        if isinstance(body, dict):
            err = body.get("error") or body.get("message") or body.get("detail")
            if isinstance(err, dict):
                err = err.get("message") or err
            return str(err)[:200]
    except ValueError:
        pass
    return res.text[:200]
