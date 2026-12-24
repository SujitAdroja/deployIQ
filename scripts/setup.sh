#!/usr/bin/env bash
# One-time setup. Installs only inside this folder (.venv, frontend/node_modules).
set -euo pipefail
cd "$(dirname "$0")/.."
command -v python3 >/dev/null || { echo "python3 is required (3.11+)"; exit 1; }
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' || { echo "Python 3.11+ is required"; exit 1; }
command -v node >/dev/null || { echo "Node.js 18+ is required"; exit 1; }
command -v git >/dev/null || { echo "git is required"; exit 1; }

if [ ! -x .venv/bin/python ]; then
  echo "==> Creating .venv"
  if ! python3 -m venv .venv >/dev/null 2>&1; then
    # Debian/Ubuntu without python3-venv: create without pip, then bootstrap pip locally.
    rm -rf .venv
    python3 -m venv --without-pip .venv
    curl -fsSL https://bootstrap.pypa.io/get-pip.py -o runtime-get-pip.py
    .venv/bin/python runtime-get-pip.py -q
    rm -f runtime-get-pip.py
  fi
fi
echo "==> Installing Python packages"
.venv/bin/python -m pip install -q --upgrade pip
.venv/bin/python -m pip install -q -r backend/requirements.txt

echo "==> Installing frontend packages"
(cd frontend && npm install --no-fund --no-audit --silent)

if [ ! -f .env ]; then cp .env.example .env; echo "==> Created .env from .env.example"; fi
mkdir -p runtime
if ! command -v google-chrome >/dev/null && ! command -v chromium >/dev/null && ! command -v chromium-browser >/dev/null && [ -z "${CHROME_PATH:-}" ]; then
  echo "!! No Chrome/Chromium found. Generated traffic needs one: set CHROME_PATH in .env,"
  echo "   or run: .venv/bin/python -m playwright install chromium  (downloads into ~/.cache)"
fi
echo "==> Setup complete. Start everything with: scripts/start.sh"
