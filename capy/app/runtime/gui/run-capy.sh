#!/usr/bin/env bash
# Supervisor loop for the Capy Electron app: restarts it when the window is
# closed or the process exits, until the stop flag ($CAPY_STATE_DIR/capy.stop)
# is raised by stop.sh.
set -euo pipefail
. "$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)/common.sh"

backoff=1
while :; do
  if [ -f "$CAPY_STOP_FLAG" ]; then
    log "stop flag present; supervisor exiting"
    break
  fi
  log "starting Capy app: ${CAPY_APP_BIN} (dbus=${DBUS_SESSION_BUS_ADDRESS:-none})"
  rc=0
  # shellcheck disable=SC2086
  "$CAPY_APP_BIN" $CAPY_APP_ARGS >> "$LOG_DIR/capy.log" 2>&1 || rc=$?
  if [ -f "$CAPY_STOP_FLAG" ]; then
    log "Capy exited rc=$rc (stop requested)"
    break
  fi
  log "Capy exited rc=$rc; restarting in ${backoff}s"
  sleep "$backoff"
  backoff=$(( backoff * 2 ))
  if [ "$backoff" -gt 5 ]; then backoff=5; fi
done
