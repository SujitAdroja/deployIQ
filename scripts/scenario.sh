#!/usr/bin/env bash
# Trigger a demo scenario (A, B, C or D) on the running stack.
. "$(dirname "$0")/common.sh"
id="${1:?usage: scripts/scenario.sh A|B|C|D}"
curl -fsS -X POST "http://127.0.0.1:$BACKEND_PORT/api/demo/scenarios/$id"; echo
