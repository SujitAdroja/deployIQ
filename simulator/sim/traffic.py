"""Generated shop traffic from a real headless browser (labelled `traffic=generated`)."""
from __future__ import annotations

import asyncio
import logging
import time

from .config import CHROME, HOST, SHOP_WEB_PORT

log = logging.getLogger("sim.traffic")
_browser_lock = asyncio.Lock()


async def run_sessions(sessions: int = 6, gap_s: float = 1.0, products: int = 2) -> dict:
    """Open the shop, add items, check out. Returns per-session results.

    Each session uses a fresh browser context. Errors are reported to DeployIQ by the shop's own
    reporter script, exactly as real visitors' errors would be.
    """
    if not CHROME:
        return {"ok": False, "error": "no Chrome/Chromium found; set CHROME_PATH", "sessions": []}
    from playwright.async_api import async_playwright

    url = f"http://{HOST}:{SHOP_WEB_PORT}/?traffic=generated"
    results = []
    async with _browser_lock:
        async with async_playwright() as p:
            browser = await p.chromium.launch(executable_path=CHROME, headless=True)
            try:
                for i in range(sessions):
                    results.append(await _one_session(browser, url, products))
                    if i < sessions - 1:
                        await asyncio.sleep(gap_s)
            finally:
                await browser.close()
    ok = sum(1 for r in results if r["checkout_ok"])
    return {"ok": True, "url": url, "sessions": results, "passed": ok, "failed": len(results) - ok}


async def _one_session(browser, url: str, products: int) -> dict:
    started = time.time()
    ctx = await browser.new_context()
    page = await ctx.new_page()
    page_errors: list[str] = []
    page.on("pageerror", lambda exc: page_errors.append(str(exc)))
    result = {"checkout_ok": False, "total_text": None, "page_errors": page_errors, "detail": ""}
    try:
        await page.goto(url, wait_until="domcontentloaded", timeout=10000)
        await page.wait_for_selector("#products button", timeout=8000)
        buttons = page.locator("#products button")
        count = await buttons.count()
        for idx in range(min(products, count)):
            await buttons.nth(idx).click()
        await page.click("#checkout")
        try:
            await page.wait_for_function(
                "() => /\\$\\d/.test(document.getElementById('order-total').textContent)", timeout=4000)
            result["checkout_ok"] = True
            result["total_text"] = await page.inner_text("#order-total")
        except Exception:  # noqa: BLE001 - timeout means checkout did not render
            result["detail"] = (await page.inner_text("#status")) or "order total never rendered"
        # Give the reporter a moment to deliver any error before the context closes.
        await page.wait_for_timeout(400)
    except Exception as exc:  # noqa: BLE001
        result["detail"] = f"session error: {exc}"
    finally:
        await ctx.close()
    result["duration_ms"] = int((time.time() - started) * 1000)
    return result
