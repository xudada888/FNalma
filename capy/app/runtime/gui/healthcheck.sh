#!/usr/bin/env bash
# Health check for the Capy headless GUI stack. Exit 0 when healthy, 1 otherwise.
# Usage: healthcheck.sh [--wait SECONDS]   (default wait 0)

set -euo pipefail
. "$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)/common.sh"

WAIT=0
if [ "${1:-}" = "--wait" ] && [ -n "${2:-}" ]; then WAIT="$2"; fi

healthy() {
  service_alive xvfb || return 1
  service_alive x11vnc || return 1
  service_alive websockify || return 1
  service_alive capy || return 1
  port_open "$CAPY_VNC_PORT" || return 1
  port_open "$CAPY_WEB_PORT" || return 1
  gateway_ok || return 1
  return 0
}

deadline=$(( $(date +%s) + WAIT ))
while :; do
  if healthy; then break; fi
  if [ "$(date +%s)" -ge "$deadline" ]; then break; fi
  sleep 1
done

FAIL=0
say() { printf '%-22s %s\n' "$1" "$2"; }

if service_alive xvfb; then say "xvfb" "ok (pid $(pid_of xvfb))"; else say "xvfb" "DOWN"; FAIL=1; fi
if service_alive x11vnc; then say "x11vnc" "ok (pid $(pid_of x11vnc))"; else say "x11vnc" "DOWN"; FAIL=1; fi
if port_open "$CAPY_VNC_PORT"; then say "vnc port" "ok (127.0.0.1:${CAPY_VNC_PORT})"; else say "vnc port" "DOWN"; FAIL=1; fi
if service_alive websockify; then say "websockify" "ok (pid $(pid_of websockify))"; else say "websockify" "DOWN"; FAIL=1; fi
if port_open "$CAPY_WEB_PORT"; then say "web port" "ok (127.0.0.1:${CAPY_WEB_PORT})"; else say "web port" "DOWN"; FAIL=1; fi
if service_alive capy; then say "capy app" "ok (pid $(pid_of capy))"; else say "capy app" "DOWN"; FAIL=1; fi
if [ -n "$CAPY_GW_PORT" ] || [ -n "$CAPY_GW_SOCK" ]; then
  if service_alive gateway; then say "gateway" "ok (pid $(pid_of gateway))"; else say "gateway" "DOWN"; FAIL=1; fi
fi
if [ -n "$CAPY_GW_PORT" ]; then
  if port_open "$CAPY_GW_PORT"; then say "gateway port" "ok (${CAPY_GW_BIND}:${CAPY_GW_PORT})"; else say "gateway port" "DOWN"; FAIL=1; fi
  if command -v curl >/dev/null 2>&1; then
    code="$(curl -s -m 3 -o /dev/null -w '%{http_code}' "http://127.0.0.1:${CAPY_GW_PORT}/" || true)"
    if [ "$code" = "302" ] || [ "$code" = "200" ]; then say "gateway http" "ok (${code} /)"; else say "gateway http" "FAIL (${code:-none})"; FAIL=1; fi
  fi
fi
if [ -n "$CAPY_GW_SOCK" ]; then
  if [ -S "$CAPY_GW_SOCK" ]; then say "gateway socket" "ok (${CAPY_GW_SOCK})"; else say "gateway socket" "MISSING"; FAIL=1; fi
fi

PAGE="vnc.html"
[ -f "$CAPY_NOVNC_WEB/$PAGE" ] || PAGE="vnc_lite.html"
if command -v curl >/dev/null 2>&1; then
  code="$(curl -s -m 3 -o /dev/null -w '%{http_code}' "http://127.0.0.1:${CAPY_WEB_PORT}/${PAGE}" || true)"
  if [ "$code" = "200" ]; then say "novnc http" "ok (200 /${PAGE})"; else say "novnc http" "FAIL (${code:-none})"; FAIL=1; fi
else
  say "novnc http" "skipped (curl not installed)"
fi

if [ "$FAIL" -eq 0 ]; then
  say "result" "HEALTHY"
  exit 0
fi
say "result" "UNHEALTHY"
exit 1
