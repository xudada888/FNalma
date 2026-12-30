#!/bin/bash
# Capy for fnOS（飞牛适配版）首次启动部署脚本（完全离线，无需 root）
# 本安装包为 x86_64 单架构（platform=x86）：
# 1) 把 payload/debs（all + 当前架构）解包到 ${TRIM_PKGVAR}/runtime/sysroot（用户态，无需 root）
# 2) 把 payload/capy-<arch>.tar.xz 解包到 ${TRIM_PKGVAR}/runtime/capy（已含简体中文汉化层）
# 日志追加到 /tmp/capy-install.log（应用目录被清理后仍可查看）
set -u

APPDEST="${TRIM_APPDEST:-}"
PKGVAR="${TRIM_PKGVAR:-}"
if [ -z "$APPDEST" ] || [ -z "$PKGVAR" ]; then
  echo "TRIM_APPDEST / TRIM_PKGVAR 未设置" >&2
  exit 1
fi
RUNTIME_DIR="$PKGVAR/runtime"
APP_DIR="$RUNTIME_DIR/capy"
SYSROOT="$RUNTIME_DIR/sysroot"
PAYLOAD="$APPDEST/runtime/payload"
LOG_DIR="$PKGVAR/logs"
LOG_TMP="${CAPY_INSTALL_LOG:-/tmp/capy-install.log}"
mkdir -p "$RUNTIME_DIR" "$LOG_DIR" "${TRIM_PKGHOME:-$PKGVAR/home}/data" 2>/dev/null || true

if command -v tee >/dev/null 2>&1; then
  exec > >(tee -a "$LOG_TMP") 2>&1
fi
printf '\n===== [%s] capy deploy (user=%s uid=%s) =====\n' "$(date '+%F %T')" "$(id -un 2>/dev/null || echo unknown)" "$(id -u)" >> "$LOG_TMP" 2>/dev/null || true

CAPY_VERSION="0.14.1"
SYSROOT_VERSION="capy-0.14.1-1"

msg_user() {
  if [ -n "${TRIM_TEMP_LOGFILE:-}" ]; then
    printf '%s\n' "$1" > "$TRIM_TEMP_LOGFILE" 2>/dev/null || true
  fi
}

log_line() {
  printf '[%s] %s\n' "$(date '+%F %T')" "$*" >> "$LOG_DIR/install.log" 2>/dev/null || true
  printf '[%s] %s\n' "$(date '+%F %T')" "$*"
}

case "$(uname -m)" in
  x86_64|amd64) ARCH="x64"; DEBARCH="amd64"; TRIPLET="x86_64-linux-gnu" ;;
  *)
    msg_user "不支持的设备 CPU 架构：$(uname -m)。本安装包仅支持 x86_64。"
    exit 1
    ;;
esac

log_line "deploy start: arch=$ARCH debarch=$DEBARCH version=$CAPY_VERSION uid=$(id -u) appdest=$APPDEST"

chmod +x "$APPDEST/runtime/gui"/*.sh "$APPDEST/runtime/gui/gateway.py" 2>/dev/null || true

sysroot_files_ok() {
  [ -f "$SYSROOT/usr/bin/Xvfb" ] || return 1
  [ -f "$SYSROOT/usr/bin/x11vnc" ] || return 1
  [ -f "$SYSROOT/usr/bin/websockify" ] || return 1
  [ -f "$SYSROOT/usr/share/novnc/vnc.html" ] || [ -f "$SYSROOT/usr/share/novnc/vnc_lite.html" ] || return 1
  return 0
}

sysroot_ok() {
  [ -f "$SYSROOT/.ready" ] || return 1
  [ "$(cat "$SYSROOT/.ready" 2>/dev/null)" = "$SYSROOT_VERSION-$ARCH" ] || return 1
  sysroot_files_ok
}

extract_deb() {
  local deb="$1"
  if command -v dpkg-deb >/dev/null 2>&1; then
    dpkg-deb -x "$deb" "$SYSROOT" >> "$LOG_TMP" 2>&1 && return 0
    log_line "dpkg-deb failed, trying python extractor: $deb"
  fi
  python3 "$APPDEST/runtime/deb_extract.py" "$deb" "$SYSROOT" >> "$LOG_TMP" 2>&1
}

write_fonts_conf() {
  mkdir -p "$SYSROOT/etc/fonts" "$SYSROOT/usr/share/fonts" "$PKGVAR/fontcache" 2>/dev/null || true
  cat > "$SYSROOT/etc/fonts/fonts.conf" <<EOF
<?xml version="1.0"?>
<!DOCTYPE fontconfig SYSTEM "urn:fontconfig:fonts.dtd">
<fontconfig>
  <dir>$SYSROOT/usr/share/fonts</dir>
  <cachedir>$PKGVAR/fontcache</cachedir>
  <alias><family>sans-serif</family><prefer><family>WenQuanYi Micro Hei</family></prefer></alias>
  <alias><family>sans</family><prefer><family>WenQuanYi Micro Hei</family></prefer></alias>
  <alias><family>serif</family><prefer><family>WenQuanYi Micro Hei</family></prefer></alias>
  <alias><family>monospace</family><prefer><family>WenQuanYi Micro Hei</family></prefer></alias>
</fontconfig>
EOF
}

discover_fix_paths() {
  local f d
  if [ ! -x "$SYSROOT/usr/bin/Xvfb" ]; then
    f="$(find "$SYSROOT" -type f -name Xvfb 2>/dev/null | head -n 1)"
    if [ -n "$f" ]; then mkdir -p "$SYSROOT/usr/bin"; chmod +x "$f" 2>/dev/null || true; ln -sf "$f" "$SYSROOT/usr/bin/Xvfb"; fi
  fi
  if [ ! -x "$SYSROOT/usr/bin/x11vnc" ]; then
    f="$(find "$SYSROOT" -type f -name x11vnc 2>/dev/null | head -n 1)"
    if [ -n "$f" ]; then mkdir -p "$SYSROOT/usr/bin"; chmod +x "$f" 2>/dev/null || true; ln -sf "$f" "$SYSROOT/usr/bin/x11vnc"; fi
  fi
  if [ ! -f "$SYSROOT/usr/share/novnc/vnc.html" ] && [ ! -f "$SYSROOT/usr/share/novnc/vnc_lite.html" ]; then
    d="$(find "$SYSROOT" -type f \( -name vnc.html -o -name vnc_lite.html \) 2>/dev/null | head -n 1)"
    if [ -n "$d" ]; then mkdir -p "$SYSROOT/usr/share"; ln -sfn "$(dirname "$d")" "$SYSROOT/usr/share/novnc"; fi
  fi
  if [ ! -x "$SYSROOT/usr/bin/websockify" ]; then
    f="$(find "$SYSROOT" -maxdepth 5 -type f -name 'websockify' 2>/dev/null | head -n 1)"
    if [ -n "$f" ]; then mkdir -p "$SYSROOT/usr/bin"; chmod +x "$f" 2>/dev/null || true; ln -sf "$f" "$SYSROOT/usr/bin/websockify"; fi
  fi
}

dump_sysroot_state() {
  log_line "--- sysroot diagnostics ---"
  log_line "usr/bin entries: $(ls "$SYSROOT/usr/bin" 2>/dev/null | tr '\n' ' ' | cut -c1-800)"
  log_line "find Xvfb: $(find "$SYSROOT" -name 'Xvfb*' 2>/dev/null | head -n 5 | tr '\n' ' ')"
  log_line "find x11vnc: $(find "$SYSROOT" -name 'x11vnc' 2>/dev/null | head -n 5 | tr '\n' ' ')"
  log_line "find vnc.html: $(find "$SYSROOT" \( -name 'vnc.html' -o -name 'vnc_lite.html' \) 2>/dev/null | head -n 5 | tr '\n' ' ')"
  log_line "payload dir: $(ls "$PAYLOAD" 2>/dev/null | tr '\n' ' ')"
  log_line "payload debs: $(ls "$PAYLOAD/debs/$DEBARCH" 2>/dev/null | tr '\n' ' ')"
}

# ---------- 1) sysroot ----------
if ! sysroot_ok; then
  if ! command -v python3 >/dev/null 2>&1; then
    msg_user "系统缺少 python3，无法部署 Capy 运行环境。请在飞牛系统设置中启用或安装 Python 3 后重试。日志：$LOG_TMP"
    exit 1
  fi
  if [ ! -d "$PAYLOAD/debs/$DEBARCH" ] || [ ! -d "$PAYLOAD/debs/all" ]; then
    msg_user "应用包缺少 $ARCH 架构的运行环境文件（payload/debs）。请重新下载 Capy 安装包。日志：$LOG_TMP"
    exit 1
  fi

  rm -rf "$SYSROOT"
  mkdir -p "$SYSROOT"
  OK_EX=0
  FAILED_EX=""
  for deb in "$PAYLOAD/debs/all"/*.deb "$PAYLOAD/debs/$DEBARCH"/*.deb; do
    [ -f "$deb" ] || continue
    if extract_deb "$deb"; then
      OK_EX=$((OK_EX + 1))
    else
      FAILED_EX="$FAILED_EX $(basename "$deb")"
    fi
  done
  log_line "debs extracted ok=$OK_EX failed=[${FAILED_EX# }]"

  discover_fix_paths
  chmod +x "$SYSROOT/usr/bin/Xvfb" "$SYSROOT/usr/bin/x11vnc" "$SYSROOT/usr/bin/websockify" "$SYSROOT/usr/bin/xauth" 2>/dev/null || true
  write_fonts_conf

  if sysroot_files_ok; then
    printf '%s\n' "$SYSROOT_VERSION-$ARCH" > "$SYSROOT/.ready"
    log_line "sysroot ready: $SYSROOT"
  else
    dump_sysroot_state
    msg_user "运行环境解包后仍不完整（缺少 Xvfb/x11vnc/noVNC 之一）。请把诊断日志 /tmp/capy-install.log 发给开发者。"
    exit 1
  fi
else
  log_line "sysroot already ready: $SYSROOT"
fi

# ---------- 2) Capy 桌面端（包内已含对应架构） ----------
# Windows 上打出的 tar.xz 可能丢失可执行位：按 ELF 魔数幂等补 +x。
# 深度 ≤3 全目录扫描（覆盖 resources/drive-fuse/drive-fuse、resources/kappu-linux/kappu-linux
# 这类嵌套辅助 ELF，此前只扫顶层导致 spawn EACCES）。
repair_exec_bits() {
  local dir="$1" f magic n=0
  [ -d "$dir" ] || return 0
  while IFS= read -r -d '' f; do
    [ -x "$f" ] && continue
    magic="$(head -c 4 -- "$f" 2>/dev/null | tr -d '\000' || true)"
    if [ "$magic" = $'\177ELF' ]; then
      chmod +x -- "$f" 2>/dev/null || true
      n=$((n + 1))
    fi
  done < <(find "$dir" -maxdepth 3 -type f -print0 2>/dev/null)
  log_line "exec bits repaired: $n new (+x) under $dir (depth<=3)"
}

installed_ok() {
  [ -f "$RUNTIME_DIR/launch-path" ] || return 1
  local bin
  bin="$(cat "$RUNTIME_DIR/launch-path" 2>/dev/null)"
  [ -n "$bin" ] && [ -x "$bin" ] || return 1
  [ -f "$RUNTIME_DIR/capy.version" ] && [ "$(cat "$RUNTIME_DIR/capy.version" 2>/dev/null)" = "$CAPY_VERSION-$ARCH" ]
}

if installed_ok; then
  log_line "desktop runtime already deployed: $CAPY_VERSION-$ARCH"
else
  cpkg="$PAYLOAD/capy-$ARCH.tar.xz"
  if [ ! -f "$cpkg" ]; then
    msg_user "应用包缺少 $ARCH 架构的 Capy 桌面端文件（payload/capy-$ARCH.tar.xz）。请重新下载 Capy 安装包。日志：$LOG_TMP"
    exit 1
  fi
  rm -rf "$APP_DIR"
  mkdir -p "$APP_DIR"
  log_line "extracting $cpkg to $APP_DIR"
  if tar -xJf "$cpkg" -C "$APP_DIR" >> "$LOG_TMP" 2>&1; then
    log_line "tar xz extraction ok"
  elif python3 "$APPDEST/runtime/tar_xz_extract.py" "$cpkg" "$APP_DIR" >> "$LOG_TMP" 2>&1; then
    log_line "python xz extraction ok"
  else
    rm -rf "$APP_DIR"
    msg_user "解压 Capy 桌面端失败（磁盘空间不足或安装包损坏）。请检查存储空间后重试；日志：$LOG_TMP"
    exit 1
  fi

  target_bin="$APP_DIR/capy"
  if [ ! -f "$target_bin" ]; then
    target_bin="$(find "$APP_DIR" -maxdepth 3 -type f -name capy | head -n 1)"
  fi
  if [ -z "$target_bin" ] || [ ! -f "$target_bin" ]; then
    dump_sysroot_state
    log_line "capy binary missing after extract: $(ls "$APP_DIR" | tr '\n' ' ')"
    msg_user "解压后的 Capy 桌面端缺少可执行文件。请重新下载安装包；日志：$LOG_TMP"
    exit 1
  fi
  chmod +x "$target_bin" 2>/dev/null || true
  printf '%s\n' "$target_bin" > "$RUNTIME_DIR/launch-path"
  printf '%s\n' "$CAPY_VERSION-$ARCH" > "$RUNTIME_DIR/capy.version"
  log_line "desktop runtime deployed: $target_bin"
fi

repair_exec_bits "$APP_DIR"

log_line "deploy finished: arch=$ARCH"
exit 0
