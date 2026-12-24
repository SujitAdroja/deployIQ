"""Capture screenshots of every screen at 1366x768 with the system Chrome.

    .venv/bin/python scripts/screenshots.py [--out docs/screenshots] [--theme light|dark] [--prefix name]
"""
from __future__ import annotations

import argparse
import os
import shutil
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default=f"http://127.0.0.1:{os.environ.get('FRONTEND_PORT', '5173')}")
    ap.add_argument("--api", default=f"http://127.0.0.1:{os.environ.get('BACKEND_PORT', '8000')}")
    ap.add_argument("--out", default=str(ROOT / "docs" / "screenshots"))
    ap.add_argument("--theme", default="light")
    ap.add_argument("--prefix", default="")
    ap.add_argument("--full", action="store_true", help="full-page screenshots")
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    incs = httpx.get(f"{args.api}/api/incidents").json()
    pages = [("overview", "/"), ("timeline", "/timeline"), ("incidents", "/incidents"), ("service-map", "/map"),
             ("ask", "/ask"), ("connections", "/connections"), ("demo", "/demo")]
    if incs:
        pages.insert(1, ("incident", f"/incidents/{incs[0]['id']}"))
        detail = httpx.get(f"{args.api}/api/incidents/{incs[0]['id']}").json()
        res = (detail["investigations"][0]["result"] or {}) if detail["investigations"] else {}
        if res.get("cause_deployment"):
            pages.append(("deployment-diff", f"/deployments/{res['cause_deployment']}?tab=diff"))
            pages.append(("deployment-logs", f"/deployments/{res['cause_deployment']}?tab=logs"))
    chrome = os.environ.get("CHROME_PATH") or shutil.which("google-chrome") or shutil.which("chromium")
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=chrome, headless=True)
        ctx = b.new_context(viewport={"width": 1366, "height": 768}, color_scheme=args.theme)
        ctx.add_init_script(f"localStorage.setItem('deployiq-theme', '{args.theme}')")
        page = ctx.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        for name, path in pages:
            page.goto(args.base + path, wait_until="networkidle")
            page.wait_for_timeout(700)
            f = out / f"{args.prefix}{name}.png"
            page.screenshot(path=str(f), full_page=args.full)
            print("saved", f)
        b.close()
    if errors:
        print("BROWSER ERRORS:")
        for e in errors:
            print("  ", e)


if __name__ == "__main__":
    main()
