# Shared helpers for the scripts. Sourced, not executed.
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RUN="$ROOT/runtime"
PIDS="$RUN/pids"
LOGS="$RUN/logs"
PY="$ROOT/.venv/bin/python"
mkdir -p "$PIDS" "$LOGS"
if [ -f "$ROOT/.env" ]; then set -a; . "$ROOT/.env"; set +a; fi
BACKEND_PORT="${BACKEND_PORT:-8000}"
FRONTEND_PORT="${FRONTEND_PORT:-5173}"
SIM_PORT="${SIM_PORT:-9000}"
SHOP_WEB_PORT="${SHOP_WEB_PORT:-9101}"
SHOP_API_PORT="${SHOP_API_PORT:-9102}"
export BACKEND_PORT FRONTEND_PORT SIM_PORT SHOP_WEB_PORT SHOP_API_PORT
export SIM_URL="${SIM_URL:-http://127.0.0.1:$SIM_PORT}"
export DEPLOYIQ_PUBLIC_URL="${DEPLOYIQ_PUBLIC_URL:-http://127.0.0.1:$BACKEND_PORT}"

port_free() {
  "$PY" - "$1" <<'PYEOF'
import socket, sys
s = socket.socket()
s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)  # ignore TIME_WAIT; only a listener counts
try:
    s.bind(("127.0.0.1", int(sys.argv[1])))
except OSError:
    sys.exit(1)
finally:
    s.close()
PYEOF
}

wait_http() {  # url seconds
  for _ in $(seq 1 "$2"); do
    if curl -fs "$1" >/dev/null 2>&1; then return 0; fi
    sleep 1
  done
  return 1
}

running() {  # name
  [ -f "$PIDS/$1.pid" ] && kill -0 "$(cat "$PIDS/$1.pid")" 2>/dev/null
}
