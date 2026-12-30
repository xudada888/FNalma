#!/usr/bin/env bash
# Shared helpers for the Capy headless GUI component (fnOS / Debian).
# Sourced by start.sh / stop.sh / status.sh / healthcheck.sh. Do not run directly.

set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
GUI_DIR="$SCRIPT_DIR"

# ---------------------------------------------------------------------------
# Configuration (all overridable through the environment)
# ---------------------------------------------------------------------------
CAPY_APP_BIN="${CAPY_APP_BIN:-}"
CAPY_APP_ARGS="${CAPY_APP_ARGS:---no-sandbox --disable-gpu --disable-dev-shm-usage}"
CAPY_STATE_DIR="${CAPY_STATE_DIR:-}"
if [ -z "$CAPY_STATE_DIR" ]; then
  if [ -n "${TRIM_PKGVAR:-}" ]; then
    CAPY_STATE_DIR="$TRIM_PKGVAR/gui"
  else
    CAPY_STATE_DIR="${XDG_STATE_HOME:-$HOME/.local/state}/capy-gui"
  fi
fi
CAPY_DATA_DIR="${CAPY_DATA_DIR:-}"
if [ -z "$CAPY_DATA_DIR" ]; then
  if [ -n "${TRIM_PKGHOME:-}" ]; then
    CAPY_DATA_DIR="$TRIM_PKGHOME/data"
  elif [ -n "${TRIM_DATA_SHARE_PATHS:-}" ]; then
    CAPY_DATA_DIR="${TRIM_DATA_SHARE_PATHS%%:*}"
  else
    CAPY_DATA_DIR="$HOME/.config"
  fi
fi
CAPY_DISPLAY_NUM="${CAPY_DISPLAY_NUM:-99}"
CAPY_SCREEN="${CAPY_SCREEN:-1440x900x24}"
CAPY_DPI="${CAPY_DPI:-96}"
CAPY_VNC_BIND="${CAPY_VNC_BIND:-127.0.0.1}"
CAPY_VNC_PORT="${CAPY_VNC_PORT:-5999}"
CAPY_WEB_BIND="${CAPY_WEB_BIND:-127.0.0.1}"
CAPY_WEB_PORT="${CAPY_WEB_PORT:-6080}"
# 对外 HTTP 入口默认关闭（走 fnOS 统一网关 app.sock）；仅当显式设置 CAPY_GW_PORT 才开 TCP
CAPY_GW_BIND="${CAPY_GW_BIND:-0.0.0.0}"
CAPY_GW_PORT="${CAPY_GW_PORT:-}"

# 端口协商的唯一事实来源：start.sh 每次启动把最终选定端口写盘（ports.env），
# 之后 gateway/status/healthcheck 都从这里读，禁止任何"默认端口+1"式猜测。
# 注意：这里在默认值之后 source，ports.env 里的值覆盖默认值。
PORTS_FILE="$CAPY_STATE_DIR/ports.env"
if [ -f "$PORTS_FILE" ]; then
  . "$PORTS_FILE" 2>/dev/null || true
fi
CAPY_GW_SOCK="${CAPY_GW_SOCK:-}"
if [ -z "$CAPY_GW_SOCK" ] && [ -n "${TRIM_APPDEST:-}" ]; then
  CAPY_GW_SOCK="$TRIM_APPDEST/app.sock"
fi
CAPY_GW_PREFIX="${CAPY_GW_PREFIX:-/app/capy}"
CAPY_NOVNC_WEB="${CAPY_NOVNC_WEB:-/usr/share/novnc}"
CAPY_RUN_USER="${CAPY_RUN_USER:-}"
CAPY_WM="${CAPY_WM:-auto}"

PID_DIR="$CAPY_STATE_DIR/pids"
LOG_DIR="$CAPY_STATE_DIR/logs"
RUN_DIR="$CAPY_STATE_DIR/run"
DISPLAY_NUM="$CAPY_DISPLAY_NUM"
DISPLAY=":${DISPLAY_NUM}"
XAUTHORITY_FILE="$RUN_DIR/xauth"
VNC_PASSWORD_FILE="$CAPY_STATE_DIR/vnc.password"
VNC_RFBAUTH_FILE="$CAPY_STATE_DIR/vnc.rfbauth"
NOVNC_URL_FILE="$CAPY_STATE_DIR/novnc-url.txt"
NOVNC_GW_URL_FILE="$CAPY_STATE_DIR/novnc-gw-url.txt"
CAPY_NOVNC_URL_FILE="$NOVNC_URL_FILE"
CAPY_GW_URL_FILE="$NOVNC_GW_URL_FILE"
CAPY_PORTS_FILE="$CAPY_STATE_DIR/ports.env"
CAPY_GUI_DIR="$GUI_DIR"
CAPY_STOP_FLAG="$CAPY_STATE_DIR/capy.stop"

CAPY_SYSROOT="${CAPY_SYSROOT:-}"
if [ -z "$CAPY_SYSROOT" ] && [ -n "${TRIM_PKGVAR:-}" ] && [ -d "$TRIM_PKGVAR/runtime/sysroot" ]; then
  CAPY_SYSROOT="$TRIM_PKGVAR/runtime/sysroot"
fi
if [ -n "$CAPY_SYSROOT" ] && [ -d "$CAPY_SYSROOT" ]; then
  case "$(uname -m)" in
    aarch64|arm64) _capy_triplet="aarch64-linux-gnu" ;;
    *) _capy_triplet="x86_64-linux-gnu" ;;
  esac
  export PATH="$CAPY_SYSROOT/usr/bin:$CAPY_SYSROOT/bin:$CAPY_SYSROOT/usr/sbin:$PATH"
  export LD_LIBRARY_PATH="$CAPY_SYSROOT/usr/lib/$_capy_triplet:$CAPY_SYSROOT/lib/$_capy_triplet:$CAPY_SYSROOT/usr/lib:$CAPY_SYSROOT/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
  export PYTHONPATH="$CAPY_SYSROOT/usr/lib/python3/dist-packages${PYTHONPATH:+:$PYTHONPATH}"
  export XDG_DATA_DIRS="$CAPY_SYSROOT/usr/share:${XDG_DATA_DIRS:-/usr/local/share:/usr/share}"
  export FONTCONFIG_FILE="$CAPY_SYSROOT/etc/fonts/fonts.conf"
  export FONTCONFIG_PATH="$CAPY_SYSROOT/etc/fonts"
  if [ -d "$CAPY_SYSROOT/usr/share/novnc" ]; then
    CAPY_NOVNC_WEB="$CAPY_SYSROOT/usr/share/novnc"
  fi
fi

export CAPY_APP_BIN CAPY_APP_ARGS CAPY_STATE_DIR CAPY_DATA_DIR CAPY_DISPLAY_NUM \
  CAPY_SCREEN CAPY_DPI CAPY_VNC_BIND CAPY_VNC_PORT CAPY_WEB_BIND CAPY_WEB_PORT \
  CAPY_GW_BIND CAPY_GW_PORT CAPY_GW_SOCK CAPY_GW_PREFIX CAPY_NOVNC_WEB CAPY_RUN_USER CAPY_WM \
  CAPY_GUI_DIR CAPY_PORTS_FILE CAPY_NOVNC_URL_FILE CAPY_GW_URL_FILE

# JSON 字符串转义（status.sh --json 用）：反斜杠与引号
jstr() {
  local s="${1:-}"
  s="${s//\\/\\\\}"
  s="${s//\"/\\\"}"
  printf '%s' "$s"
}

# gateway 健康判定：进程在、TCP 入口在监听；启用了统一网关 socket 时还要求 socket 在位
gateway_ok() {
  if [ -z "$CAPY_GW_SOCK" ] && [ -z "$CAPY_GW_PORT" ]; then
    return 0
  fi
  service_alive gateway || return 1
  if [ -n "$CAPY_GW_SOCK" ] && [ ! -S "$CAPY_GW_SOCK" ]; then
    return 1
  fi
  if [ -n "$CAPY_GW_PORT" ] && ! port_open "$CAPY_GW_PORT"; then
    return 1
  fi
  return 0
}

# ---------------------------------------------------------------------------
# Never run as root: drop to the package user (or fail loudly)
# ---------------------------------------------------------------------------
if [ "$(id -u)" -eq 0 ]; then
  _target="${CAPY_RUN_USER:-}"
  if [ -z "$_target" ]; then
    _target="$(stat -c %U -- "$GUI_DIR" 2>/dev/null || true)"
  fi
  if [ -z "$_target" ] || [ "$_target" = "root" ]; then
    echo "capy-gui: refusing to run as root; launch as the package user or set CAPY_RUN_USER" >&2
    exit 77
  fi
  _self="$0"
  case "$_self" in
    /*) ;;
    *) _self="$(pwd)/$_self" ;;
  esac
  if command -v runuser >/dev/null 2>&1; then
    cd / && exec runuser -u "$_target" -- bash "$_self" "$@"
  elif command -v setpriv >/dev/null 2>&1; then
    cd / && exec setpriv --reuid="$_target" --regid="$(id -g "$_target")" --init-groups -- bash "$_self" "$@"
  else
    echo "capy-gui: running as root but runuser/setpriv are unavailable; refusing" >&2
    exit 77
  fi
fi

# ---------------------------------------------------------------------------
# Logging / small utilities
# ---------------------------------------------------------------------------
log() { printf '[capy-gui %s] %s\n' "$(date '+%F %T')" "$*"; }
warn() { printf '[capy-gui %s] WARN: %s\n' "$(date '+%F %T')" "$*" >&2; }
die() { printf '[capy-gui %s] ERROR: %s\n' "$(date '+%F %T')" "$*" >&2; exit 1; }

is_loopback() {
  case "${1:-}" in
    127.0.0.1|::1) return 0 ;;
    *) return 1 ;;
  esac
}

require_loopback() {
  if ! is_loopback "$CAPY_VNC_BIND"; then
    die "CAPY_VNC_BIND must be 127.0.0.1 (got '$CAPY_VNC_BIND')"
  fi
  if ! is_loopback "$CAPY_WEB_BIND"; then
    die "CAPY_WEB_BIND must be 127.0.0.1 (got '$CAPY_WEB_BIND')"
  fi
}

port_open() {
  local port="$1"
  (exec 3<>"/dev/tcp/127.0.0.1/${port}") >/dev/null 2>&1
}

pid_of() {
  local file="$PID_DIR/$1.pid"
  [ -f "$file" ] || return 1
  local pid
  pid="$(cat "$file" 2>/dev/null || true)"
  case "$pid" in ''|*[!0-9]*) return 1 ;; esac
  printf '%s\n' "$pid"
}

pg_alive() {
  local pg="$1"
  [ -n "$pg" ] && kill -0 -- "-${pg}" 2>/dev/null
}

service_alive() {
  local pg
  pg="$(pid_of "$1")" || return 1
  pg_alive "$pg"
}

# Launch a command in its own session / process group so the whole tree can be
# signalled at once. Records the group id in pids/<name>.pid.
spawn_service() {
  local name="$1"; shift
  local logfile="$LOG_DIR/${name}.log"
  mkdir -p "$PID_DIR" "$LOG_DIR"
  setsid "$@" >>"$logfile" 2>&1 </dev/null &
  local pid=$!
  printf '%s\n' "$pid" >"$PID_DIR/${name}.pid"
  sleep 0.05
  if ! kill -0 "$pid" 2>/dev/null; then
    warn "$name exited immediately; last log lines:"
    tail -n 15 "$logfile" >&2 || true
    return 1
  fi
  local sid
  sid="$(ps -o sid= -p "$pid" 2>/dev/null | tr -d ' ' || true)"
  if [ -n "$sid" ] && [ "$sid" != "$pid" ]; then
    printf '%s\n' "$sid" >"$PID_DIR/${name}.pid"
  fi
  return 0
}

# Terminate the whole process group of one service (TERM, grace, then KILL).
kill_service() {
  local name="$1"
  local file="$PID_DIR/${name}.pid"
  [ -f "$file" ] || return 0
  local pg
  pg="$(cat "$file" 2>/dev/null || true)"
  rm -f "$file"
  case "$pg" in ''|*[!0-9]*) return 0 ;; esac
  if ! pg_alive "$pg"; then
    return 0
  fi
  kill -TERM -- "-${pg}" 2>/dev/null || true
  local i
  for i in $(seq 1 50); do
    pg_alive "$pg" || return 0
    sleep 0.1
  done
  kill -KILL -- "-${pg}" 2>/dev/null || true
  for i in $(seq 1 20); do
    pg_alive "$pg" || return 0
    sleep 0.1
  done
  return 0
}

# Last-resort sweep: processes recorded nowhere but clearly ours.
sweep_leftovers() {
  local uid
  uid="$(id -u)"
  pkill -u "$uid" -TERM -f "Xvfb ${DISPLAY}( |$)" 2>/dev/null || true
  pkill -u "$uid" -TERM -f "x11vnc .*-rfbport ${CAPY_VNC_PORT}( |$)" 2>/dev/null || true
  pkill -u "$uid" -TERM -f "websockify.*${CAPY_WEB_BIND}:${CAPY_WEB_PORT}( |$)" 2>/dev/null || true
  pkill -u "$uid" -TERM -f "gateway.py" 2>/dev/null || true
  sleep 0.3
  pkill -u "$uid" -KILL -f "Xvfb ${DISPLAY}( |$)" 2>/dev/null || true
  pkill -u "$uid" -KILL -f "x11vnc .*-rfbport ${CAPY_VNC_PORT}( |$)" 2>/dev/null || true
  pkill -u "$uid" -KILL -f "websockify.*${CAPY_WEB_BIND}:${CAPY_WEB_PORT}( |$)" 2>/dev/null || true
  pkill -u "$uid" -KILL -f "gateway.py" 2>/dev/null || true
}

clean_x_locks() {
  local lock="/tmp/.X${DISPLAY_NUM}-lock"
  local sock="/tmp/.X11-unix/X${DISPLAY_NUM}"
  if [ -f "$lock" ]; then
    local lpid
    lpid="$(tr -dc '0-9' < "$lock" 2>/dev/null || true)"
    if [ -z "$lpid" ] || ! kill -0 "$lpid" 2>/dev/null; then
      rm -f "$lock" 2>/dev/null || true
    fi
  fi
  if [ -S "$sock" ]; then
    if ! pgrep -u "$(id -u)" -f "Xvfb ${DISPLAY}( |$)" >/dev/null 2>&1; then
      rm -f "$sock" 2>/dev/null || true
    fi
  fi
}

stop_all() {
  # Reverse start order, then sweep.
  : > "$CAPY_STOP_FLAG" 2>/dev/null || true
  kill_service capy
  kill_service fcitx5
  kill_service fcitx
  kill_service wm
  kill_service dbus
  kill_service gateway
  kill_service websockify
  kill_service x11vnc
  kill_service xvfb
  sweep_leftovers
  clean_x_locks
  rm -f "$VNC_PASSWORD_FILE" "$VNC_RFBAUTH_FILE" "$NOVNC_URL_FILE" "$NOVNC_GW_URL_FILE" 2>/dev/null || true
  [ -n "$CAPY_GW_SOCK" ] && rm -f "$CAPY_GW_SOCK" 2>/dev/null || true
  rmdir "$PID_DIR" 2>/dev/null || true
}

# Restore executable bits on the Electron runtime (Windows-built archives
# lose them). Idempotent and cheap: ELF magic scan, depth <= 3 (covers nested
# helpers like resources/drive-fuse/drive-fuse and resources/kappu-linux/*).
repair_exec_bits() {
  local dir="$1" f magic
  [ -n "$dir" ] && [ -d "$dir" ] || return 0
  while IFS= read -r -d '' f; do
    [ -x "$f" ] && continue
    magic="$(head -c 4 -- "$f" 2>/dev/null | tr -d '\000' || true)"
    if [ "$magic" = $'\177ELF' ]; then
      chmod +x -- "$f" 2>/dev/null || true
      log "restored executable bit: ${f#$dir/}"
    fi
  done < <(find "$dir" -maxdepth 3 -type f -print0 2>/dev/null)
  return 0
}

repair_runtime_perms() {
  local bin="${1:-$CAPY_APP_BIN}"
  [ -n "$bin" ] || return 0
  repair_exec_bits "$(dirname -- "$bin")"
  return 0
}

# Start a private session bus on a unix socket inside our own runtime dir.
# Never fatal: Electron runs fine without a session bus, so the caller may
# continue with DBUS_SESSION_BUS_ADDRESS unset.
start_session_dbus() {
  unset DBUS_SESSION_BUS_ADDRESS
  local dbus_bin net_bus conf sock
  dbus_bin="$(command -v dbus-daemon 2>/dev/null || true)"
  if [ -z "$dbus_bin" ]; then
    log "dbus-daemon not found in PATH; continuing without a session bus"
    return 0
  fi
  mkdir -p "$RUN_DIR" "$LOG_DIR"
  sock="$RUN_DIR/bus"
  conf="$RUN_DIR/dbus-session.conf"
  rm -f "$sock"
  cat > "$conf" <<EOF
<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-Bus Bus Configuration 1.0//EN"
 "http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">
<busconfig>
  <type>session</type>
  <listen>unix:path=$sock</listen>
  <auth>EXTERNAL</auth>
  <policy context="default">
    <allow send_destination="*" eavesdrop="true"/>
    <allow eavesdrop="true"/>
    <allow own="*"/>
  </policy>
</busconfig>
EOF
  if spawn_service dbus env -u LD_LIBRARY_PATH -u PYTHONPATH "$dbus_bin" --config-file="$conf" --nofork; then
    local i
    for i in $(seq 1 30); do
      [ -S "$sock" ] && break
      sleep 0.1
    done
    if [ -S "$sock" ] && service_alive dbus; then
      export DBUS_SESSION_BUS_ADDRESS="unix:path=$sock"
      log "private session bus at unix:path=$sock"
      return 0
    fi
    kill_service dbus || true
  fi
  rm -f "$sock"
  warn "private session bus did not start (see $LOG_DIR/dbus.log)"
  return 1
}

any_running() {
  local s
  for s in xvfb x11vnc websockify gateway wm fcitx5 fcitx capy; do
    if service_alive "$s"; then return 0; fi
  done
  return 1
}
