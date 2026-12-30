#!/usr/bin/env bash
# Start the full Capy headless GUI stack as the package (non-root) user:
#   Xvfb :N -> x11vnc (loopback + random password) -> websockify/noVNC
#   (127.0.0.1:6080) -> gateway (fnOS unified gateway app.sock, optional TCP)
#   -> optional WM -> fcitx (Chinese pinyin input) -> Capy Electron app
#   (supervised: restarts automatically when the window is closed).
# Idempotent: exits 0 if everything is already running.
# 端口协商：本脚本是唯一写 ports.env 的地方（Xvfb/x11vnc/websockify/gateway 全部
# 从这里或从 gateway 启动时读入的 ports.env 取端口），status/healthcheck 亦然。

set -euo pipefail
. "$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)/common.sh"

# 软件渲染从 Xvfb/x11vnc 起就要生效（source common.sh 之后、Xvfb 之前导出）
export LIBGL_ALWAYS_SOFTWARE=1
# 中文输入法（fcitx）与简体中文 locale
export LANG="${CAPY_LANG:-zh_CN.UTF-8}"
export LC_CTYPE="${CAPY_LANG:-zh_CN.UTF-8}"
export XMODIFIERS="@im=fcitx"
export GTK_IM_MODULE="fcitx"
export QT_IM_MODULE="fcitx"
export SDL_IM_MODULE="fcitx"
export GLFW_IM_MODULE="ibus"
if [ -f "$GUI_DIR/zh_CN.locale" ] && [ -z "${LOCPATH:-}" ]; then
  export LOCPATH="$GUI_DIR"
fi

require_loopback

if any_running; then
  # gateway + socket 计入"完整在跑"判定，防止 main start 早退时 gateway 缺失
  if service_alive xvfb && service_alive x11vnc && service_alive websockify \
     && service_alive capy && gateway_ok; then
    log "already running"
    exit 0
  fi
  log "partial stack detected; cleaning up before start"
  stop_all
fi

mkdir -p "$PID_DIR" "$LOG_DIR" "$RUN_DIR"
chmod 700 "$CAPY_STATE_DIR" "$RUN_DIR"
rm -f "$CAPY_STOP_FLAG" 2>/dev/null || true

# Clean leftovers from an unclean previous run (stale pids / X lock / socket).
if [ -f "$PID_DIR/xvfb.pid" ] || [ -f "/tmp/.X${DISPLAY_NUM}-lock" ]; then
  stop_all || true
  rm -f "$CAPY_STOP_FLAG" 2>/dev/null || true
fi

# ---------------------------------------------------------------------------
# Preflight
# ---------------------------------------------------------------------------
for bin in Xvfb x11vnc websockify setsid; do
  command -v "$bin" >/dev/null 2>&1 || die "missing dependency: $bin"
done

if [ -z "$CAPY_APP_BIN" ]; then
  for cand in \
    "${TRIM_APPDEST:-/nonexistent}/capy-app/capy" \
    "$GUI_DIR/../capy-app/capy" \
    /var/apps/capy/target/capy-app/capy \
    /usr/lib/capy/capy /opt/capy/capy; do
    if [ -x "$cand" ]; then CAPY_APP_BIN="$cand"; break; fi
  done
fi
[ -n "$CAPY_APP_BIN" ] || die "CAPY_APP_BIN is not set and no default Capy binary was found"
[ -f "$CAPY_APP_BIN" ] || die "CAPY_APP_BIN not found: $CAPY_APP_BIN"
repair_runtime_perms "$CAPY_APP_BIN"
[ -x "$CAPY_APP_BIN" ] || die "CAPY_APP_BIN is not executable: $CAPY_APP_BIN"

NOVNC_DIR="$CAPY_NOVNC_WEB"
[ -f "$NOVNC_DIR/vnc.html" ] || [ -f "$NOVNC_DIR/vnc_lite.html" ] || \
  die "noVNC web root not found at $NOVNC_DIR (set CAPY_NOVNC_WEB)"

if [ -S "/tmp/.X11-unix/X${DISPLAY_NUM}" ] && pgrep -u "$(id -u)" -f "Xvfb ${DISPLAY}( |$)" >/dev/null 2>&1; then
  die "display ${DISPLAY} is still served by another Xvfb"
fi

# ---------------------------------------------------------------------------
# 端口协商（唯一写 ports.env 的地方）：占用则从基准端口向上找空闲端口，
# 找到后立即写盘；gateway/status/healthcheck 一律读盘，不做任何"默认端口+1"猜测。
# ---------------------------------------------------------------------------
pick_free_port() {
  local start="$1" p i
  for ((i = 0; i < 500; i++)); do
    p=$((start + i))
    if ! port_open "$p"; then
      printf '%s\n' "$p"
      return 0
    fi
  done
  return 1
}

PORTS_CHANGED=0
take_free_port() {
  local label="$1" base="$2" var="$3" cur fresh
  cur="${!var}"
  if ! port_open "$cur"; then
    return 0
  fi
  fresh="$(pick_free_port "$base")" || die "no free port for $label in $base..$((base + 499))"
  printf -v "$var" '%s' "$fresh"
  PORTS_CHANGED=1
  log "$label port $cur busy; negotiated $fresh"
}
take_free_port vnc 5900 CAPY_VNC_PORT
take_free_port web 6080 CAPY_WEB_PORT
if [ -n "$CAPY_GW_PORT" ]; then
  take_free_port gw "$CAPY_GW_PORT" CAPY_GW_PORT
fi
if [ "$PORTS_CHANGED" = 1 ] || [ ! -f "$PORTS_FILE" ]; then
  (umask 077; printf 'CAPY_VNC_PORT=%s\nCAPY_WEB_PORT=%s\nCAPY_GW_PORT=%s\n' \
    "$CAPY_VNC_PORT" "$CAPY_WEB_PORT" "$CAPY_GW_PORT" > "$PORTS_FILE")
fi
export CAPY_VNC_PORT CAPY_WEB_PORT CAPY_GW_PORT

if [ -n "$CAPY_GW_SOCK" ] || [ -n "$CAPY_GW_PORT" ]; then
  command -v python3 >/dev/null 2>&1 || die "missing dependency: python3 (for gateway.py)"
  [ -f "$GUI_DIR/gateway.py" ] || die "missing gateway.py next to start.sh"
fi

FAILED=0
rollback() {
  if [ "$FAILED" -eq 1 ]; then
    warn "startup failed; rolling back"
    stop_all || true
  fi
}
trap rollback EXIT
trap 'FAILED=1; exit 1' ERR

# ---------------------------------------------------------------------------
# 1. Xvfb (unix socket only, no TCP listener)
# ---------------------------------------------------------------------------
umask 077
X_AUTH_ARGS=()
if command -v xauth >/dev/null 2>&1; then
  rm -f "$XAUTHORITY_FILE"
  COOKIE="$(od -An -N16 -tx1 /dev/urandom | tr -d ' \n')"
  if xauth -f "$XAUTHORITY_FILE" -q add "${DISPLAY}" . "$COOKIE" >/dev/null 2>&1; then
    chmod 600 "$XAUTHORITY_FILE"
    export XAUTHORITY="$XAUTHORITY_FILE"
    X_AUTH_ARGS=(-auth "$XAUTHORITY_FILE")
  else
    warn "xauth cookie creation failed; continuing without X auth"
  fi
else
  warn "xauth not installed; Xvfb runs with -ac (local socket only)"
fi

XVFB_ARGS=("${DISPLAY}" -screen 0 "$CAPY_SCREEN" -dpi "$CAPY_DPI" -nolisten tcp -noreset +extension RANDR +render)
if [ -n "${CAPY_SYSROOT:-}" ] && [ -d "$CAPY_SYSROOT/usr/lib/xorg/modules" ]; then
  XVFB_ARGS+=(-modulepath "$CAPY_SYSROOT/usr/lib/xorg/modules")
fi
if [ "${#X_AUTH_ARGS[@]}" -gt 0 ]; then
  XVFB_ARGS+=("${X_AUTH_ARGS[@]}")
else
  XVFB_ARGS+=(-ac)
fi
log "starting Xvfb ${DISPLAY} (${CAPY_SCREEN}) LIBGL_ALWAYS_SOFTWARE=${LIBGL_ALWAYS_SOFTWARE}"
spawn_service xvfb Xvfb "${XVFB_ARGS[@]}"

for _ in $(seq 1 100); do
  [ -S "/tmp/.X11-unix/X${DISPLAY_NUM}" ] && break
  sleep 0.1
done
if [ ! -S "/tmp/.X11-unix/X${DISPLAY_NUM}" ]; then
  FAILED=1
  die "Xvfb did not create /tmp/.X11-unix/X${DISPLAY_NUM}"
fi

export DISPLAY
export XDG_RUNTIME_DIR="$RUN_DIR"
XDG_CONFIG_HOME="$CAPY_DATA_DIR"
export XDG_CONFIG_HOME
mkdir -p "$XDG_CONFIG_HOME"
if [ -z "${HOME:-}" ] || [ ! -w "${HOME:-/nonexistent}" ]; then
  export HOME="$CAPY_STATE_DIR/home"
  mkdir -p "$HOME"
fi
export XDG_CACHE_HOME="$CAPY_STATE_DIR/cache"
mkdir -p "$XDG_CACHE_HOME"
if [ -z "${TMPDIR:-}" ] || [ ! -w "${TMPDIR:-/nonexistent}" ]; then
  if [ ! -w /tmp ]; then
    export TMPDIR="$RUN_DIR/tmp"
    mkdir -p "$TMPDIR"
  fi
fi
[ -n "${XAUTHORITY:-}" ] && export XAUTHORITY

# ---------------------------------------------------------------------------
# 2. x11vnc with an 8-char random password, loopback only
#    XDAMAGE on (default), -wait 5 -defer 10 keeps CPU low without visible lag.
# ---------------------------------------------------------------------------
gen_password() {
  local pw=""
  while [ "${#pw}" -lt 8 ]; do
    pw="$(LC_ALL=C tr -dc 'A-Za-z2-9' </dev/urandom 2>/dev/null | head -c 8 || true)"
  done
  printf '%s' "$pw"
}
VNC_PASSWORD="$(gen_password)"
(umask 077; printf '%s' "$VNC_PASSWORD" > "$VNC_PASSWORD_FILE")
rm -f "$VNC_RFBAUTH_FILE"
x11vnc -storepasswd "$VNC_PASSWORD" "$VNC_RFBAUTH_FILE" >/dev/null 2>&1 || {
  FAILED=1
  die "failed to store x11vnc password"
}
chmod 600 "$VNC_RFBAUTH_FILE" "$VNC_PASSWORD_FILE"

VNC_ARGS=(-display "$DISPLAY" -localhost -rfbport "$CAPY_VNC_PORT"
  -rfbauth "$VNC_RFBAUTH_FILE" -forever -shared -wait 5 -defer 10 -ncache 0
  -quiet -o "$LOG_DIR/x11vnc.log")
if [ -n "${XAUTHORITY:-}" ]; then
  VNC_ARGS+=(-auth "$XAUTHORITY")
fi
log "starting x11vnc on ${CAPY_VNC_BIND}:${CAPY_VNC_PORT} (random password)"
spawn_service x11vnc x11vnc "${VNC_ARGS[@]}"

# ---------------------------------------------------------------------------
# 3. websockify + noVNC on 127.0.0.1:$CAPY_WEB_PORT
# ---------------------------------------------------------------------------
log "starting websockify on ${CAPY_WEB_BIND}:${CAPY_WEB_PORT} -> ${CAPY_VNC_BIND}:${CAPY_VNC_PORT}"
spawn_service websockify websockify --web "$NOVNC_DIR" "${CAPY_WEB_BIND}:${CAPY_WEB_PORT}" \
  "${CAPY_VNC_BIND}:${CAPY_VNC_PORT}"

for _ in $(seq 1 100); do
  port_open "$CAPY_VNC_PORT" && break
  sleep 0.1
done
port_open "$CAPY_VNC_PORT" || { FAILED=1; die "x11vnc did not listen on ${CAPY_VNC_PORT}"; }
for _ in $(seq 1 100); do
  port_open "$CAPY_WEB_PORT" && break
  sleep 0.1
done
port_open "$CAPY_WEB_PORT" || { FAILED=1; die "websockify did not listen on ${CAPY_WEB_PORT}"; }

# noVNC URL. resize=local (client-side scaling, sharp in any iframe size),
# auto-connect with this start's random VNC password.
PASSWORD_ENC="$VNC_PASSWORD"
PAGE="vnc.html"
[ -f "$NOVNC_DIR/$PAGE" ] || PAGE="vnc_lite.html"
QUERY="autoconnect=1&resize=local&quality=7&compression=2&reconnect=true&password=${PASSWORD_ENC}"
(umask 077; printf 'http://127.0.0.1:%s/%s?%s\n' "$CAPY_WEB_PORT" "$PAGE" "$QUERY" > "$NOVNC_URL_FILE")

# ---------------------------------------------------------------------------
# 4. Gateway proxy: fnOS unified gateway app.sock (primary entry) and optional
#    TCP listener when CAPY_GW_PORT is set explicitly.
# ---------------------------------------------------------------------------
if [ -n "$CAPY_GW_SOCK" ]; then
  mkdir -p "$(dirname -- "$CAPY_GW_SOCK")"
  rm -f "$CAPY_GW_SOCK"
fi
if [ -n "$CAPY_GW_PORT" ] || [ -n "$CAPY_GW_SOCK" ]; then
  (umask 077; printf '/%s?%s\n' "$PAGE" "$QUERY" > "$NOVNC_GW_URL_FILE")
  log "starting gateway (socket ${CAPY_GW_SOCK:-none}, tcp ${CAPY_GW_PORT:-off}, backend ${CAPY_WEB_BIND}:${CAPY_WEB_PORT})"
  CAPY_GW_BACKEND_HOST="$CAPY_WEB_BIND" CAPY_GW_BACKEND_PORT="$CAPY_WEB_PORT" \
    CAPY_PORTS_FILE="$PORTS_FILE" \
    CAPY_GW_URL_FILE="$NOVNC_GW_URL_FILE" \
    CAPY_GUI_DIR="$GUI_DIR" \
    spawn_service gateway python3 "$GUI_DIR/gateway.py"
  if [ -n "$CAPY_GW_PORT" ]; then
    for _ in $(seq 1 100); do
      port_open "$CAPY_GW_PORT" && break
      sleep 0.1
    done
    port_open "$CAPY_GW_PORT" || { FAILED=1; die "gateway did not listen on ${CAPY_GW_BIND}:${CAPY_GW_PORT}"; }
  fi
  if [ -n "$CAPY_GW_SOCK" ]; then
    for _ in $(seq 1 100); do
      [ -S "$CAPY_GW_SOCK" ] && break
      sleep 0.1
    done
    [ -S "$CAPY_GW_SOCK" ] || { FAILED=1; die "gateway did not create ${CAPY_GW_SOCK}"; }
  fi
fi

# ---------------------------------------------------------------------------
# 5. Optional window manager (lets the Electron window size/position properly)
# ---------------------------------------------------------------------------
umask 022
WM_BIN=""
if [ "$CAPY_WM" = "auto" ]; then
  for cand in openbox fluxbox matchbox-window-manager xfwm4 icewm twm; do
    if command -v "$cand" >/dev/null 2>&1; then WM_BIN="$cand"; break; fi
  done
else
  WM_BIN="$CAPY_WM"
fi
if [ -n "$WM_BIN" ]; then
  log "starting window manager: $WM_BIN"
  spawn_service wm "$WM_BIN" || warn "window manager $WM_BIN failed to start; continuing without it"
fi

# ---------------------------------------------------------------------------
# 6. Private session bus (Electron + fcitx)
# ---------------------------------------------------------------------------
if [ "${CAPY_USE_DBUS:-1}" = "1" ]; then
  start_session_dbus || warn "no private session bus; starting Capy without one"
fi

# ---------------------------------------------------------------------------
# 7. fcitx (Chinese pinyin input) — optional, never fatal
# ---------------------------------------------------------------------------
start_ime() {
  local fc=""
  if command -v fcitx5 >/dev/null 2>&1; then fc="fcitx5"
  elif command -v fcitx >/dev/null 2>&1; then fc="fcitx"; fi
  if [ -z "$fc" ]; then
    log "fcitx not found; Chinese input method disabled"
    return 0
  fi
  if [ "$fc" = "fcitx5" ]; then
    mkdir -p "$XDG_CONFIG_HOME/fcitx5"
    if [ ! -f "$XDG_CONFIG_HOME/fcitx5/profile" ]; then
      cat > "$XDG_CONFIG_HOME/fcitx5/profile" <<'PROF'
[Groups/0]
Name=Default
Default Layout=us
DefaultIM=pinyin

[Groups/0/Items/0]
Name=keyboard-us
Layout=

[Groups/0/Items/1]
Name=pinyin
Layout=

[GroupOrder]
0=Default
PROF
    fi
    spawn_service fcitx5 "$fc" -r || warn "fcitx5 failed to start"
  else
    mkdir -p "$XDG_CONFIG_HOME/fcitx"
    if [ ! -f "$XDG_CONFIG_HOME/fcitx/profile" ]; then
      cat > "$XDG_CONFIG_HOME/fcitx/profile" <<'PROF'
[Profile]
EnabledIMList=fcitx-keyboard-us:True,pinyin:True
IMName=fcitx-keyboard-us
PROF
    fi
    spawn_service fcitx "$fc" -d -r || warn "fcitx failed to start"
  fi
  sleep 0.3
  if [ -x "${CAPY_SYSROOT:-/nonexistent}/usr/bin/fcitx-remote" ] || command -v fcitx-remote >/dev/null 2>&1; then
    log "ime: $fc started (Ctrl+Space toggles Chinese/English)"
  else
    log "ime: $fc started"
  fi
}
start_ime || true

# ---------------------------------------------------------------------------
# 8. Capy Electron app (supervised loop: auto-restart on exit)
# ---------------------------------------------------------------------------
# shellcheck disable=SC2206
APP_EXTRA=($CAPY_APP_ARGS)
export CAPY_APP_BIN CAPY_APP_ARGS
log "starting Capy supervisor (app: ${CAPY_APP_BIN}, dbus=${DBUS_SESSION_BUS_ADDRESS:-none})"
spawn_service capy bash "$GUI_DIR/run-capy.sh"

for _ in $(seq 1 50); do
  service_alive capy && break
  sleep 0.1
done
if ! service_alive capy; then
  FAILED=1
  die "Capy supervisor exited right after start; see $LOG_DIR/capy.log"
fi

FAILED=0
trap - EXIT ERR
log "ready: display=${DISPLAY} vnc=${CAPY_VNC_BIND}:${CAPY_VNC_PORT} web=${CAPY_WEB_BIND}:${CAPY_WEB_PORT} gateway_sock=${CAPY_GW_SOCK:-none} ports.env=${PORTS_FILE}"
log "novnc url file: ${NOVNC_URL_FILE}"
[ -n "$CAPY_GW_PORT" ] && log "browser entry: http://<NAS_IP>:${CAPY_GW_PORT}/"
[ -n "$CAPY_GW_SOCK" ] && log "gateway socket: ${CAPY_GW_SOCK}"
exit 0
