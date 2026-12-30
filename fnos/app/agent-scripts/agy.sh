#!/bin/sh
# Install the Antigravity CLI (agy) from its official manifest (reachable from China).
set -eu
a=$(uname -m)
case "$a" in
    x86_64|amd64) m=https://antigravity-cli-auto-updater-974169037036.us-central1.run.app/manifests/linux_amd64.json ;;
    aarch64|arm64) m=https://antigravity-cli-auto-updater-974169037036.us-central1.run.app/manifests/linux_arm64.json ;;
    *) echo "unsupported arch $a" >&2; exit 1 ;;
esac
url=$(curl -fsSL "$m" | node -e 'let s="";process.stdin.on("data",d=>s+=d).on("end",()=>{const j=JSON.parse(s);const u=j.url||(j.platforms&&j.platforms[process.argv[1]]||{}).url;if(!u)process.exit(1);process.stdout.write(u)})' linux_amd64)
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
curl -fsSL "$url" -o "$tmp/a.tgz"
tar -xzf "$tmp/a.tgz" -C "$tmp"
bin=$(find "$tmp" -type f -name antigravity | head -1)
[ -n "$bin" ] || { echo "antigravity binary not found in archive" >&2; exit 1; }
mkdir -p "$HOME/.local/bin"
cp "$bin" "$HOME/.local/bin/agy"
chmod 755 "$HOME/.local/bin/agy"
echo "installed $HOME/.local/bin/agy"
