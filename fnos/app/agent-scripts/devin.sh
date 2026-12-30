#!/bin/sh
# Install the Devin CLI from its vendor manifest (reachable from China).
set -eu
a=$(uname -m)
case "$a" in x86_64|amd64) p=x86_64-unknown-linux ;; aarch64|arm64) p=aarch64-unknown-linux ;; *) echo "unsupported arch $a" >&2; exit 1 ;; esac
url=$(curl -fsSL "https://static.devin.ai/cli/current/manifest.json" | node -e 'let s="";process.stdin.on("data",d=>s+=d).on("end",()=>{const j=JSON.parse(s);const u=(j.platforms&&j.platforms[process.argv[1]]||{}).url||j.url;if(!u)process.exit(1);process.stdout.write(u)})' "$p")
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
curl -fsSL "$url" -o "$tmp/a.tgz"
tar -xzf "$tmp/a.tgz" -C "$tmp"
bin=$(find "$tmp" -type f -name devin | head -1)
[ -n "$bin" ] || { echo "devin binary not found in archive" >&2; exit 1; }
mkdir -p "$HOME/.local/bin"
cp "$bin" "$HOME/.local/bin/devin"
chmod 755 "$HOME/.local/bin/devin"
echo "installed $HOME/.local/bin/devin"
