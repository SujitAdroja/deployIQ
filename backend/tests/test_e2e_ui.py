"""Playwright: scenario A from healthy, to broken, to approved, to recovered, through the UI."""
import os
import shutil
from pathlib import Path

import httpx
import pytest

pytestmark = pytest.mark.e2e
SHOTS = Path(__file__).resolve().parents[2] / "docs" / "screenshots"


def test_scenario_a_through_the_ui(e2e_stack):
    from playwright.sync_api import expect, sync_playwright
    chrome = os.environ.get("CHROME_PATH") or shutil.which("google-chrome") or shutil.which("chromium")
    if not chrome:
        pytest.skip("no Chrome/Chromium available")
    ui, api = e2e_stack["ui"], e2e_stack["api"]
    SHOTS.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=chrome, headless=True)
        page = browser.new_page(viewport={"width": 1366, "height": 768})
        expect.set_options(timeout=30_000)

        # Healthy
        page.goto(f"{ui}/demo")
        page.get_by_role("button", name="Reset everything").click()
        expect(page.get_by_role("button", name="Resetting…")).to_be_visible(timeout=15_000)
        expect(page.get_by_role("button", name="Reset everything")).to_be_enabled(timeout=180_000)
        expect(page.get_by_text("Reset complete", exact=True)).to_be_visible()
        page.goto(f"{ui}/")
        expect(page.get_by_text("No active incidents.")).to_be_visible()
        expect(page.get_by_text("Simulated providers")).to_be_visible()
        page.goto(f"{ui}/demo")
        page.get_by_role("button", name="Send 3 checkouts").click()
        expect(page.get_by_text("3 checkouts succeeded")).to_be_visible(timeout=90_000)
        page.screenshot(path=str(SHOTS / "demo-1-healthy.png"))

        # Broken
        page.get_by_role("button", name="Run A").click()
        expect(page.get_by_text("traffic finished: 0 checkouts succeeded, 6 failed", exact=True)).to_be_visible(timeout=180_000)
        page.goto(f"{ui}/incidents")
        page.get_by_role("link", name="TypeError").first.click()
        expect(page.get_by_text("Confirmed", exact=True)).to_be_visible(timeout=90_000)
        expect(page.get_by_text("total_amount").first).to_be_visible()
        expect(page.get_by_text("Use explicit amount naming in checkout response").first).to_be_visible()  # the API commit is the cause
        expect(page.get_by_text("Only changed web/index.html; did not touch web/app.js", exact=False)).to_be_visible()  # the decoy, ruled out
        page.screenshot(path=str(SHOTS / "demo-2-broken-incident.png"))

        # Approve the rollback
        page.get_by_role("button", name="Review and approve").first.click()
        dialog = page.get_by_role("dialog")
        expect(dialog.get_by_text("Current version")).to_be_visible()
        expect(dialog.get_by_text("Target version")).to_be_visible()
        expect(dialog.get_by_text("auto-deploy OFF", exact=False)).to_be_visible()
        page.screenshot(path=str(SHOTS / "demo-3-approval-dialog.png"))
        dialog.get_by_role("button", name="Approve rollback").click()

        # Recovered
        expect(page.get_by_text("Resolved.", exact=True)).to_be_visible(timeout=150_000)
        expect(page.get_by_text("3 of 3 checkouts succeeded").first).to_be_visible()
        page.screenshot(path=str(SHOTS / "demo-4-recovered.png"), full_page=True)
        browser.close()

    check = httpx.post(f"{e2e_stack['sim']}/sim/traffic", json={"sessions": 2, "reason": "test"}, timeout=120).json()
    assert check["passed"] == 2 and check["failed"] == 0
