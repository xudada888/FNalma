#!/bin/bash
# Alma for fnOS: first-run runtime bootstrap.
#
# The package itself is architecture-independent and small (<300 MB): on the
# first start it detects the CPU architecture and downloads the official,
# unmodified alma-server release tarball plus Alma's agent packages from
# mainland-China-reachable sources (npmmirror + a GitHub release mirror).
#
# Everything is stored in $TRIM_PKGHOME/alma-runtime and persists across
# restarts/upgrades. Set ALMA_RUNTIME_DIR to place it elsewhere.
#
# Sources (all overridable from the environment):
#   ALMA_GH_MIRROR       GitHub release mirror prefix (default @GH_MIRROR@;
#                        empty string falls back to github.com only)
#   ALMA_NPM_REGISTRY    npm registry (default @NPM_REGISTRY@)
#   ALMA_NPM_FALLBACK    registry tried when the first one fails
#                        (default @NPM_REGISTRY_FALLBACK@)
#   ALMA_SERVER_VERSION  alma-server version to fetch (default @VERSION@)

set -u

APP_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
HOME_DIR="${TRIM_PKGHOME:-$HOME}"
RUNTIME_DIR="${ALMA_RUNTIME_DIR:-$HOME_DIR/alma-runtime}"
VERSION="${ALMA_SERVER_VERSION:-@VERSION@}"
GH_MIRROR="${ALMA_GH_MIRROR-@GH_MIRROR@}"
NPM_REGISTRY="${ALMA_NPM_REGISTRY:-@NPM_REGISTRY@}"
NPM_FALLBACK="${ALMA_NPM_FALLBACK:-@NPM_REGISTRY_FALLBACK@}"
AGENTS_JSON="$APP_DIR/agents-package.json"

log() { echo "[alma-bootstrap] $*"; }

fail() {
    log "ERROR: $*"
    if [ -n "${TRIM_TEMP_LOGFILE:-}" ]; then
        echo "Alma 首次启动需要联网下载运行环境，但下载失败：$*" >"$TRIM_TEMP_LOGFILE"
    fi
    exit 1
}

case "$(uname -m)" in
    x86_64 | amd64) SERVER_ARCH=x64 ;;
    aarch64 | arm64) SERVER_ARCH=arm64 ;;
    *) fail "不支持的 CPU 架构：$(uname -m)" ;;
esac

if [ -x "$RUNTIME_DIR/server/bin/alma-server" ] && [ -x "$RUNTIME_DIR/server/runtime/node" ]; then
    log "runtime already installed at $RUNTIME_DIR"
    exit 0
fi

command -v curl >/dev/null 2>&1 || fail "missing curl (无法联网下载运行环境)"
command -v tar >/dev/null 2>&1 || fail "missing tar (无法解压运行环境)"
mkdir -p "$RUNTIME_DIR" || fail "cannot create $RUNTIME_DIR"

REL_PATH="yetone/alma-releases/releases/download/v${VERSION}/alma-server-${VERSION}-linux-${SERVER_ARCH}.tar.gz"
TARBALL="$RUNTIME_DIR/alma-server-${VERSION}-linux-${SERVER_ARCH}.tar.gz"

URLS=()
if [ -n "$GH_MIRROR" ]; then
    URLS+=("${GH_MIRROR}https://github.com/${REL_PATH}")
fi
URLS+=("https://github.com/${REL_PATH}")

download_server() {
    local tmp="$TARBALL.part"
    local url
    for url in "${URLS[@]}"; do
        log "downloading alma-server ${VERSION} (${SERVER_ARCH}): $url"
        rm -f "$tmp"
        if curl -fL --connect-timeout 20 --retry 2 --retry-delay 2 -o "$tmp" "$url"; then
            if [ -s "$tmp" ]; then
                mv "$tmp" "$TARBALL"
                return 0
            fi
        fi
        log "download failed from $url, trying next source"
    done
    rm -f "$tmp"
    return 1
}

if [ ! -s "$TARBALL" ]; then
    download_server || fail "所有下载源都失败了（alma-server ${VERSION} ${SERVER_ARCH}）"
fi

log "extracting alma-server to $RUNTIME_DIR/server"
STAGE="$RUNTIME_DIR/.server-extract.$$"
rm -rf "$STAGE"
mkdir -p "$STAGE"
if ! tar -xzf "$TARBALL" -C "$STAGE" --strip-components=1; then
    rm -rf "$STAGE"
    rm -f "$TARBALL"
    fail "alma-server 压缩包解压失败"
fi
rm -rf "$RUNTIME_DIR/server"
mv "$STAGE" "$RUNTIME_DIR/server" || fail "无法安装运行环境到 $RUNTIME_DIR/server"
chmod +x "$RUNTIME_DIR/server/bin/alma-server" "$RUNTIME_DIR/server/runtime/node" 2>/dev/null

NODE="$RUNTIME_DIR/server/runtime/node"
BUN="$RUNTIME_DIR/server/resources/bun/bun"
export PATH="$RUNTIME_DIR/server/runtime:$PATH"

# ---- agents (npm packages via the bundled bun; npmmirror first) ----
AGENTS_DIR="$RUNTIME_DIR/agents"
if [ -f "$AGENTS_JSON" ] && [ -x "$BUN" ]; then
    mkdir -p "$AGENTS_DIR"
    cp "$AGENTS_JSON" "$AGENTS_DIR/package.json"
    cat >"$AGENTS_DIR/bunfig.toml" <<EOF
[install]
registry = "$NPM_REGISTRY"
EOF
    log "installing agents from $NPM_REGISTRY"
    if ! (cd "$AGENTS_DIR" && "$BUN" install --registry "$NPM_REGISTRY"); then
        log "npmmirror install failed; retrying with $NPM_FALLBACK"
        (cd "$AGENTS_DIR" && "$BUN" install --registry "$NPM_FALLBACK") ||
            log "WARNING: agent installation failed; rerun the app after fixing the network (rm -rf $AGENTS_DIR)"
    fi
else
    log "WARNING: no bundled bun or agents manifest, skipping agents"
fi

# ---- native agent CLIs that are not on npm (best effort) ----
NATIVE_DIR="$RUNTIME_DIR/agents/native"
mkdir -p "$NATIVE_DIR"

json_field() {
    "$NODE" -e '
let s = "";
process.stdin.on("data", d => s += d).on("end", () => {
  try {
    const j = JSON.parse(s);
    const p = process.argv[1];
    let v = "";
    if (p) v = j && j.platforms && j.platforms[p] && j.platforms[p].url;
    if (!v) v = j && j.url;
    console.log(v || "");
  } catch (e) { console.log(""); }
});' "$1"
}

install_tar_binary() {
    local name="$1" want="$2" url="$3"
    local dest_dir="$NATIVE_DIR/$name"
    [ -x "$dest_dir/$name" ] && return 0
    mkdir -p "$dest_dir"
    local tgz="$dest_dir/$name.tar.gz"
    if ! curl -fL --connect-timeout 20 --max-time 900 -o "$tgz" "$url"; then
        log "WARNING: could not download $name ($url)"
        rm -f "$tgz"
        return 1
    fi
    local tmpdir
    tmpdir=$(mktemp -d)
    if ! tar -xzf "$tgz" -C "$tmpdir"; then
        log "WARNING: could not extract $name archive"
        rm -rf "$tmpdir" "$tgz"
        return 1
    fi
    local bin
    bin=$(find "$tmpdir" -type f -name "$want*" | head -n 1)
    if [ -z "$bin" ]; then
        log "WARNING: $name binary not found in archive"
        rm -rf "$tmpdir" "$tgz"
        return 1
    fi
    mv "$bin" "$dest_dir/$name"
    chmod +x "$dest_dir/$name"
    rm -rf "$tmpdir" "$tgz"
    log "installed $name"
}

if [ -x "$NODE" ]; then
    AGY_MANIFEST_PLAT="linux_amd64"
    [ "$SERVER_ARCH" = "arm64" ] && AGY_MANIFEST_PLAT="linux_arm64"
    AGY_URL=$(curl -fsSL --connect-timeout 15 --max-time 60 \
        "https://antigravity-cli-auto-updater-974169037036.us-central1.run.app/manifests/${AGY_MANIFEST_PLAT}.json" 2>/dev/null |
        json_field "")
    if [ -n "$AGY_URL" ]; then
        install_tar_binary agy antigravity "$AGY_URL" || true
    else
        log "WARNING: could not resolve Antigravity CLI manifest"
    fi

    DEVIN_PLAT="x86_64-unknown-linux"
    [ "$SERVER_ARCH" = "arm64" ] && DEVIN_PLAT="aarch64-unknown-linux"
    DEVIN_URL=$(curl -fsSL --connect-timeout 15 --max-time 60 \
        "https://static.devin.ai/cli/current/manifest.json" 2>/dev/null |
        json_field "$DEVIN_PLAT")
    if [ -n "$DEVIN_URL" ]; then
        install_tar_binary devin devin "$DEVIN_URL" || true
    else
        log "WARNING: could not resolve Devin CLI manifest"
    fi
fi

log "Alma runtime ready at $RUNTIME_DIR ($VERSION, linux-${SERVER_ARCH})"
