"""Builds runtime/shop-repo, a real git repo with an ordinary-looking history, from shop-template."""
from __future__ import annotations

import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import gitrepo
from .config import REPO, TEMPLATE

MAYA = ("Maya Chen", "maya@example.com")
THEO = ("Theo Park", "theo@example.com")
ANA = ("Ana Ruiz", "ana@example.com")

MAP_LINE = '    {"id": "map", "name": "Trail map set", "price": 9.75, "description": "Waterproof, six regions."},\n'
FOOTER_NEW = "<footer>Orders ship in two working days.</footer>"
FOOTER_OLD = "<footer>Ships in 2 days.</footer>"
EMPTY_CART_TEST = '''

def test_empty_cart_rejected():
    assert client.post("/checkout", json={"items": []}).status_code == 400
'''


def _edit(path: Path, old: str, new: str) -> None:
    text = path.read_text()
    if old not in text:
        raise ValueError(f"expected text not found in {path}")
    path.write_text(text.replace(old, new, 1))


def build_repo() -> None:
    if REPO.exists():
        shutil.rmtree(REPO)
    REPO.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(TEMPLATE, REPO, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
    gitrepo.git("init", "-q", "-b", "main", cwd=REPO)
    gitrepo.git("config", "user.name", "Shop Maintainer", cwd=REPO)
    gitrepo.git("config", "user.email", "shop@example.com", cwd=REPO)
    gitrepo.git("config", "commit.gpgsign", "false", cwd=REPO)

    readme = (REPO / "README.md").read_text()
    (REPO / "README.md").unlink()
    _edit(REPO / "api/catalog.py", MAP_LINE, "")
    _edit(REPO / "web/index.html", FOOTER_NEW, FOOTER_OLD)
    _edit(REPO / "api/test_app.py", EMPTY_CART_TEST, "\n")

    start = datetime.now(timezone.utc) - timedelta(days=6)

    def at(days: float) -> str:
        return (start + timedelta(days=days)).isoformat()

    gitrepo.commit_all(REPO, "Initial shop: catalog, checkout and storefront", MAYA, at(0))
    (REPO / "api/test_app.py").write_text((REPO / "api/test_app.py").read_text().rstrip("\n") + "\n" + EMPTY_CART_TEST)
    gitrepo.commit_all(REPO, "Add checkout test for empty cart", ANA, at(1.2))
    (REPO / "README.md").write_text(readme)
    gitrepo.commit_all(REPO, "Add README for local development", MAYA, at(2.1))
    _edit(REPO / "web/index.html", FOOTER_OLD, FOOTER_NEW)
    gitrepo.commit_all(REPO, "Clarify shipping note in footer", THEO, at(3.4))
    _edit(REPO / "api/catalog.py", '"Merino blend, two pairs."},\n', '"Merino blend, two pairs."},\n' + MAP_LINE)
    gitrepo.commit_all(REPO, "Add trail map set to catalog", ANA, at(4.6))
    _edit(REPO / "web/style.css", "button { font: inherit; padding: 6px 12px;", "button { font: inherit; padding: 6px 14px;")
    gitrepo.commit_all(REPO, "Give buttons a little more room", THEO, at(5.5))


# Scenario commits. Messages are deliberately ordinary: nothing here tells an investigator the answer.

def _commit(files: dict[str, tuple[str, str]], message: str, author: tuple[str, str]) -> str:
    for rel, (old, new) in files.items():
        _edit(REPO / rel, old, new)
    return gitrepo.commit_all(REPO, message, author)


def precondition_ok(rel: str, needle: str) -> bool:
    path = REPO / rel
    return path.exists() and needle in path.read_text()


def commit_api_rename() -> str:
    return _commit({
        "api/app.py": ('        "total": round(total, 2),\n', '        "total_amount": round(total, 2),\n'),
        "api/test_app.py": ('    assert body["total"] == 18.99\n', '    assert body["total_amount"] == 18.99\n'),
    }, "Use explicit amount naming in checkout response", MAYA)


def commit_web_footer() -> str:
    return _commit({
        "web/index.html": (FOOTER_NEW, "<footer>Orders ship in two working days. Holiday orders ship from 2 January.</footer>"),
    }, "Update footer copy for holiday shipping", THEO)


def commit_api_env() -> str:
    return _commit({
        "api/app.py": ('SHIPPING_FLAT = 4.99\n',
                       '# Regional tax rates are looked up from the tax service.\n'
                       'TAX_SERVICE_URL = os.environ["TAX_SERVICE_URL"]\n\nSHIPPING_FLAT = 4.99\n'),
    }, "Read tax service location from environment", MAYA)


def commit_web_item_count() -> str:
    return _commit({
        "web/app.js": ("  document.getElementById('order-lines').textContent = order.line_count + ' line(s)';\n",
                       "  document.getElementById('order-lines').textContent = order.items.length + ' item(s)';\n"),
    }, "Show item count in order summary", THEO)


def commit_api_copy() -> str:
    return _commit({
        "api/catalog.py": ('"USB-C rechargeable, three modes."', '"USB-C rechargeable, three light modes."'),
    }, "Tweak lantern description", ANA)
