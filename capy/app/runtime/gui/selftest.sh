#!/usr/bin/env bash
# Self-test for the Capy headless GUI component.
# Run as a NON-ROOT user on a Debian host that has:
#   xvfb x11vnc websockify novnc xauth iproute2 curl procps psmisc python3
# It launches a stub "Capy app" (sleep) instead of Electron, exercises
# start/status/healthcheck/stop and asserts the security requirements.
# Usage: selftest.sh [--gateway]

set -euo pipefail
SELF_DIR="$(cd -- "$(dirname -- "$0")" && pwd -P)"
[ "$(id -u)" -ne 0 ] || { echo "selftest must run as a non-root user" >&2; exit 77; }

MODE=plain
[ "${1:-}" = "--gateway" ] && MODE=gateway

TMP="$(mktemp -d "${TMPDIR:-/tmp}/capy-gui-test.XXXXXX")"
STUB="$TMP/stub-capy"
cat >"$STUB" <<'EOF'
#!/usr/bin/env bash
sleep 600
EOF
chmod +x "$STUB"

export CAPY_STATE_DIR="$TMP/state"
export CAPY_DATA_DIR="$TMP/data"
export CAPY_APP_BIN="$STUB"
export CAPY_DISPLAY_NUM="${TEST_DISPLAY:-97}"
export CAPY_VNC_PORT="${TEST_VNC_PORT:-5977}"
export CAPY_WEB_PORT="${TEST_WEB_PORT:-6080}"
export CAPY_NOVNC_WEB="${CAPY_NOVNC_WEB:-/usr/share/novnc}"
unset TRIM_APPDEST TRIM_PKGVAR TRIM_DATA_SHARE_PATHS CAPY_GW_SOCK || true
if [ "$MODE" = gateway ]; then
  export CAPY_GW_SOCK="$TMP/app.sock"
  export CAPY_GW_PREFIX="/app/capy"
fi

PASS=0; FAIL=0
ok()   { PASS=$((PASS+1)); echo "PASS: $*"; }
bad()  { FAIL=$((FAIL+1)); echo "FAIL: $*" >&2; }
check() { local msg="$1"; shift; if "$@"; then ok "$msg"; else bad "$msg"; fi; }
cleanup() {
  bash "$SELF_DIR/stop.sh" >/dev/null 2>&1 || true
  rm -rf "$TMP"
}
trap cleanup EXIT

echo "== start (mode=$MODE) =="
bash "$SELF_DIR/start.sh"

echo "== start again (idempotent) =="
bash "$SELF_DIR/start.sh"

echo "== status =="
bash "$SELF_DIR/status.sh"
bash "$SELF_DIR/status.sh" --json
echo "== healthcheck =="
bash "$SELF_DIR/healthcheck.sh" --wait 5

# --- assertions -------------------------------------------------------------
check "status reports running" bash "$SELF_DIR/status.sh" >/dev/null
check "healthcheck succeeds" bash "$SELF_DIR/healthcheck.sh" >/dev/null

# 1. loopback only
LISTEN="$(ss -H -ltnp 2>/dev/null | grep -E ':('"$CAPY_VNC_PORT"'|'"$CAPY_WEB_PORT"')\b' || true)"
if [ -n "$LISTEN" ]; then
  if echo "$LISTEN" | awk '{print $4}' | grep -qvE '^127\.0\.0\.1:'; then
    bad "non-loopback listener found: $LISTEN"
  else
    ok "all TCP listeners bound to 127.0.0.1"
  fi
else
  bad "could not find our listening sockets in ss output"
  ss -H -ltn || true
fi

# 2. x11vnc: random password, rfb auth, localhost
PW="$(cat "$CAPY_STATE_DIR/vnc.password" 2>/dev/null || true)"
check "vnc password is 8 chars" test "${#PW}" -eq 8
check "vnc password not the default" test "$PW" != "password"
check "rfb auth file exists" test -f "$CAPY_STATE_DIR/vnc.rfbauth"
check "password file is 0600" bash -c "stat -c %a '$CAPY_STATE_DIR/vnc.password' | grep -qx 600"
VNC_CMD="$(ps -o args= -p "$(cat "$CAPY_STATE_DIR/pids/x11vnc.pid")")"
check "x11vnc uses -localhost" bash -c "echo '$VNC_CMD' | grep -q -- '-localhost'"
check "x11vnc uses -rfbauth" bash -c "echo '$VNC_CMD' | grep -q -- '-rfbauth'"
check "x11vnc has no -nopw" bash -c "! echo '$VNC_CMD' | grep -q -- '-nopw'"

# 3. non-root execution
check "all services owned by current non-root user" bash -c \
  "for f in xvfb x11vnc websockify capy; do pg=\$(cat '$CAPY_STATE_DIR/pids/'\$f'.pid'); [ \"\$(stat -c %U /proc/\$pg)\" = \"\$(id -un)\" ] || exit 1; done"

# 4. noVNC served on 127.0.0.1
PAGE="vnc.html"; [ -f "$CAPY_NOVNC_WEB/vnc.html" ] || PAGE="vnc_lite.html"
check "noVNC ${PAGE} returns 200" bash -c \
  "curl -fsS -o /dev/null -w '%{http_code}' http://127.0.0.1:${CAPY_WEB_PORT}/${PAGE} | grep -qx 200"
check "novnc-url has autoconnect=1&resize=scale" bash -c \
  "grep -q 'autoconnect=1&resize=scale' '$CAPY_STATE_DIR/novnc-url.txt'"
check "novnc-url embeds password" bash -c \
  "grep -q 'password=$PW' '$CAPY_STATE_DIR/novnc-url.txt'"

if [ "$MODE" = gateway ]; then
  check "gateway socket exists" test -S "$CAPY_GW_SOCK"
  check "gateway serves noVNC over unix socket" bash -c \
    "curl -fsS -o /dev/null -w '%{http_code}' --unix-socket '$CAPY_GW_SOCK' http://localhost/app/capy/${PAGE} | grep -qx 200"
  check "gateway strips prefix (root path redirects or 404, not hang)" bash -c \
    "curl -s -m 3 -o /dev/null -w '%{http_code}' --unix-socket '$CAPY_GW_SOCK' http://localhost/app/capy/nonexistent | grep -qE '^[234]'"
  check "gw url file written" test -f "$CAPY_STATE_DIR/novnc-gw-url.txt"
fi

# 5. process tree recorded
for f in xvfb x11vnc websockify capy; do
  check "pid file $f exists" test -f "$CAPY_STATE_DIR/pids/$f.pid"
done

echo "== stop =="
bash "$SELF_DIR/stop.sh"
check "stop is idempotent" bash "$SELF_DIR/stop.sh" >/dev/null
sleep 0.3
LEFT="$(pgrep -u "$(id -u)" -af "Xvfb :97|rfbport 5977|websockify.*:${CAPY_WEB_PORT}|gateway.py|stub-capy" || true)"
check "no leftover processes after stop" test -z "$LEFT"
if [ -n "$LEFT" ]; then echo "leftovers: $LEFT" >&2; fi
check "vnc port closed" bash -c "! (exec 3<>/dev/tcp/127.0.0.1/${CAPY_VNC_PORT}) 2>/dev/null"
check "web port closed" bash -c "! (exec 3<>/dev/tcp/127.0.0.1/${CAPY_WEB_PORT}) 2>/dev/null"
if [ "$MODE" = gateway ]; then
  check "gateway socket removed" test ! -e "$CAPY_GW_SOCK"
fi
check "X lock cleaned" test ! -e "/tmp/.X97-lock"
check "secrets cleaned" test ! -e "$CAPY_STATE_DIR/vnc.password"
check "status reports not running" bash -c "! '$SELF_DIR/status.sh' >/dev/null 2>&1"
check "healthcheck fails after stop" bash -c "! '$SELF_DIR/healthcheck.sh' >/dev/null 2>&1"

echo
echo "RESULT: pass=$PASS fail=$FAIL"
[ "$FAIL" -eq 0 ]
