#!/usr/bin/env bash
# Returns everything to a healthy state. Safe to run repeatedly.
. "$(dirname "$0")/common.sh"
if curl -fs "http://127.0.0.1:$BACKEND_PORT/api/health" >/dev/null 2>&1; then
  echo "==> Resetting the running stack"
  curl -fs -X POST "http://127.0.0.1:$BACKEND_PORT/api/demo/reset" >/dev/null
  sleep 1
  for _ in $(seq 1 180); do
    if curl -fs "http://127.0.0.1:$BACKEND_PORT/api/demo/status" | "$PY" -c 'import sys,json; sys.exit(0 if not json.load(sys.stdin)["deployiq"]["resetting"] else 1)'; then
      echo "==> Reset complete"; exit 0
    fi
    sleep 1
  done
  echo "!! Reset did not finish in time; see runtime/logs/"; exit 1
else
  echo "==> Stack not running: clearing runtime state (it is rebuilt on next start)"
  "$(dirname "$0")/stop.sh" >/dev/null
  rm -rf "$RUN/deployiq.db" "$RUN/deployiq.db-wal" "$RUN/deployiq.db-shm" "$RUN/sim" "$RUN/shop-repo" "$RUN/worktrees"
  echo "==> Done. Start with scripts/start.sh"
fi
