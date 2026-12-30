#!/usr/bin/env bash
# Restart just the Capy app (used by the gateway /restart endpoint): kill the
# supervisor's process group and start a fresh one.
set -euo pipefail
. "$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)/common.sh"

mkdir -p "$PID_DIR" "$LOG_DIR" "$RUN_DIR"
rm -f "$CAPY_STOP_FLAG" 2>/dev/null || true
kill_service capy
sleep 0.2
spawn_service capy bash "$GUI_DIR/run-capy.sh"
echo "capy restarted"
