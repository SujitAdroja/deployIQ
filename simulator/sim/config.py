"""Simulator settings. Everything binds to 127.0.0.1."""
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RUNTIME = Path(os.environ.get("DEPLOYIQ_RUNTIME", ROOT / "runtime"))
REPO = RUNTIME / "shop-repo"
WORKTREES = RUNTIME / "worktrees"
SIM_DIR = RUNTIME / "sim"
STATE_FILE = SIM_DIR / "state.json"
TEMPLATE = ROOT / "shop-template"

HOST = "127.0.0.1"
SIM_PORT = int(os.environ.get("SIM_PORT", "9000"))
SHOP_WEB_PORT = int(os.environ.get("SHOP_WEB_PORT", "9101"))
SHOP_API_PORT = int(os.environ.get("SHOP_API_PORT", "9102"))
INSTANCE_PORT_START = int(os.environ.get("SIM_INSTANCE_PORT_START", "9200"))
INSTANCE_PORT_END = INSTANCE_PORT_START + 100
BACKEND_PORT = int(os.environ.get("BACKEND_PORT", "8000"))
DEPLOYIQ_URL = os.environ.get("DEPLOYIQ_PUBLIC_URL", f"http://{HOST}:{BACKEND_PORT}")

PYTHON = sys.executable
CHROME = os.environ.get("CHROME_PATH") or shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")

REPO_OWNER = "trailhead"
REPO_NAME = "shop"
