#!/usr/bin/env bash
# Report the state of the Capy headless GUI stack.
# Usage: status.sh [--json]
# Exit code 0 when every required service (incl. gateway when enabled) is alive, 3 otherwise.

set -euo pipefail
. "$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)/common.sh"

JSON=0
[ "${1:-}" = "--json" ] && JSON=1

svc_state() {
  local name="$1" pid="-" alive="false"
  # 占位符 '-'：pid 文件缺失时 read 不会把 alive 吞进第一个变量（--json 非法 JSON 的根源）
  if pid="$(pid_of "$name")" && pg_alive "$pid"; then
    alive="true"
  fi
  printf '%s %s' "${pid:--}" "$alive"
}

read -r X_PID X_UP <<<"$(svc_state xvfb)"
read -r V_PID V_UP <<<"$(svc_state x11vnc)"
read -r W_PID W_UP <<<"$(svc_state websockify)"
read -r G_PID G_UP <<<"$(svc_state gateway)"
read -r M_PID M_UP <<<"$(svc_state wm)"
read -r C_PID C_UP <<<"$(svc_state capy)"

X_SOCK=false
[ -S "/tmp/.X11-unix/X${DISPLAY_NUM}" ] && X_SOCK=true
V_PORT=false; port_open "$CAPY_VNC_PORT" && V_PORT=true
W_PORT=false; port_open "$CAPY_WEB_PORT" && W_PORT=true
GW_PORT=false
if [ -n "$CAPY_GW_PORT" ] && port_open "$CAPY_GW_PORT"; then GW_PORT=true; fi
GW_SOCK=false
if [ -n "$CAPY_GW_SOCK" ] && [ -S "$CAPY_GW_SOCK" ]; then GW_SOCK=true; fi

# gateway 计入 RUNNING：进程在，且 TCP 入口在监听（启用了统一网关 socket 时 socket 也要在）
RUNNING=false
if [ "$X_UP" = true ] && [ "$V_UP" = true ] && [ "$W_UP" = true ] && gateway_ok && [ "$C_UP" = true ]; then
  RUNNING=true
fi

if [ "$JSON" -eq 1 ]; then
  printf '{"running":%s,"display":":%s","state_dir":"%s","data_dir":"%s","ports_file":"%s","vnc":{"pid":"%s","alive":%s,"bind":"%s","port":%s,"listening":%s},"web":{"pid":"%s","alive":%s,"bind":"%s","port":%s,"listening":%s},"gateway":{"pid":"%s","alive":%s,"bind":"%s","port":%s,"listening":%s,"socket":"%s","present":%s},"wm":{"pid":"%s","alive":%s},"capy":{"pid":"%s","alive":%s},"novnc_url_file":"%s"}\n' \
    "$RUNNING" "$DISPLAY_NUM" "$(jstr "$CAPY_STATE_DIR")" "$(jstr "$CAPY_DATA_DIR")" "$(jstr "$PORTS_FILE")" \
    "$V_PID" "$V_UP" "$(jstr "$CAPY_VNC_BIND")" "$CAPY_VNC_PORT" "$V_PORT" \
    "$W_PID" "$W_UP" "$(jstr "$CAPY_WEB_BIND")" "$CAPY_WEB_PORT" "$W_PORT" \
    "$G_PID" "$G_UP" "$(jstr "$CAPY_GW_BIND")" "${CAPY_GW_PORT:-0}" "$GW_PORT" \
    "$(jstr "$CAPY_GW_SOCK")" "$GW_SOCK" \
    "$M_PID" "$M_UP" "$C_PID" "$C_UP" "$(jstr "$NOVNC_URL_FILE")"
else
  printf 'running      : %s\n' "$RUNNING"
  printf 'display      : :%s (socket=%s)\n' "$DISPLAY_NUM" "$X_SOCK"
  printf 'state dir    : %s\n' "$CAPY_STATE_DIR"
  printf 'data dir     : %s\n' "$CAPY_DATA_DIR"
  printf 'ports file   : %s\n' "$PORTS_FILE"
  printf 'xvfb         : pid=%s alive=%s\n' "$X_PID" "$X_UP"
  printf 'x11vnc       : pid=%s alive=%s listening=%s %s:%s\n' "$V_PID" "$V_UP" "$V_PORT" "$CAPY_VNC_BIND" "$CAPY_VNC_PORT"
  printf 'websockify   : pid=%s alive=%s listening=%s %s:%s\n' "$W_PID" "$W_UP" "$W_PORT" "$CAPY_WEB_BIND" "$CAPY_WEB_PORT"
  printf 'gateway      : pid=%s alive=%s listening=%s %s:%s sock=%s present=%s\n' "$G_PID" "$G_UP" "$GW_PORT" "$CAPY_GW_BIND" "${CAPY_GW_PORT:-0}" "${CAPY_GW_SOCK:-none}" "$GW_SOCK"
  printf 'wm           : pid=%s alive=%s\n' "$M_PID" "$M_UP"
  printf 'capy app     : pid=%s alive=%s\n' "$C_PID" "$C_UP"
  if [ -f "$NOVNC_URL_FILE" ]; then printf 'novnc url    : %s\n' "$(cat "$NOVNC_URL_FILE")"; fi
  if [ -f "$NOVNC_GW_URL_FILE" ]; then printf 'gateway path : %s\n' "$(cat "$NOVNC_GW_URL_FILE")"; fi
fi

if [ "$RUNNING" = true ]; then exit 0; else exit 3; fi
