#!/usr/bin/env bash
# Starts simulator, backend and frontend in the background. Logs: runtime/logs/
set -euo pipefail
. "$(dirname "$0")/common.sh"
cd "$ROOT"
[ -x "$PY" ] || { echo "Run scripts/setup.sh first"; exit 1; }

start() {  # name port health_url cmd...
  local name=$1 port=$2 url=$3; shift 3
  if running "$name"; then echo "  $name already running"; return; fi
  if ! port_free "$port"; then
    echo "!! Port $port (for $name) is already in use by another process."
    echo "   Set a different port in .env (see .env.example) and run again. Nothing was killed."
    exit 1
  fi
  setsid "$@" >"$LOGS/$name.log" 2>&1 < /dev/null &
  echo $! > "$PIDS/$name.pid"
  if ! wait_http "$url" 60; then
    echo "!! $name did not become ready. See runtime/logs/$name.log"; exit 1
  fi
  echo "  $name ready on 127.0.0.1:$port"
}

for p in "$SHOP_WEB_PORT" "$SHOP_API_PORT"; do
  if ! running sim && ! port_free "$p"; then
    echo "!! Shop port $p is in use. Set SHOP_WEB_PORT / SHOP_API_PORT in .env."; exit 1
  fi
done
echo "==> Starting"
start sim "$SIM_PORT" "http://127.0.0.1:$SIM_PORT/sim/health" bash -c "cd simulator && exec '$PY' -m sim.main"
start backend "$BACKEND_PORT" "http://127.0.0.1:$BACKEND_PORT/api/health" \
  bash -c "cd backend && exec '$PY' -m uvicorn deployiq.main:app --host 127.0.0.1 --port $BACKEND_PORT"
start frontend "$FRONTEND_PORT" "http://127.0.0.1:$FRONTEND_PORT/" \
  bash -c "cd frontend && exec npx vite --host 127.0.0.1 --port $FRONTEND_PORT --strictPort"
echo
echo "DeployIQ     http://127.0.0.1:$FRONTEND_PORT"
echo "Shop (sim)   http://127.0.0.1:$SHOP_WEB_PORT"
echo "API docs     http://127.0.0.1:$BACKEND_PORT/docs"
echo "Stop with scripts/stop.sh"
