#!/usr/bin/env python3
"""Build an offline Alma fnOS (飞牛 NAS) .fpk.

    python3 fnos/build.py --arch all     # one universal package (platform=all, both runtimes)
    python3 fnos/build.py --arch x86     # x86_64 only (platform=x86)
    python3 fnos/build.py --arch arm     # aarch64 only (platform=arm)

The package contains the official, unmodified alma-server Linux release(s)
(runtime, server and Web UI), so the NAS needs no network to run; agents are
installed by the user from Alma's UI (npm-based agents default to the
npmmirror registry exported by cmd/main). The "all" package carries both
server/x64 and server/arm64 and cmd/main picks one with `uname -m`.
Signed with the fnOS developer certificate.

Output: fnos/dist/alma-<version>-<x86|arm|all>.fpk

Environment:
    ALMA_GH_MIRROR      GitHub release mirror prefix for the server tarball (default https://ghproxy.net/ )
    FNPACK_BIN          fnpack binary (default: PATH, then ~/.capy/work/dl/fnpack-1.3.4.exe)
    FNOS_SIGN_KEY       signing key file (default ~/.capy/work/fnos-signing/developer.key)
    FNOS_SIGN_CERT      signing certificate file (default ~/.capy/work/fnos-signing/developer.crt)
    FNOS_NO_SIGN=1      build unsigned (local debugging only)
    ALMA_SERVER_TARBALL_x64 / ALMA_SERVER_TARBALL_arm64  already downloaded official server tarball
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import urllib.request
import concurrent.futures

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FNOS = os.path.join(ROOT, "fnos")
BUILD = os.path.join(FNOS, ".build")
DIST = os.path.join(FNOS, "dist")
SERVICE_PORT = 23001
DEFAULT_VERSION = "0.4.3256"
NPM_REGISTRY = "https://registry.npmmirror.com"
GH_MIRROR = "https://ghproxy.net/"
SERVER_URL = "https://github.com/yetone/alma-releases/releases/download/v{version}/alma-server-{version}-linux-{arch}.tar.gz"

ARCHES = {
    "x86": {"platform": "x86", "servers": ["x64"]},
    "arm": {"platform": "arm", "servers": ["arm64"]},
    "all": {"platform": "all", "servers": ["x64", "arm64"]},
}


def log(msg: str) -> None:
    print(msg, flush=True)


def http_json(url: str, timeout: int = 30):
    req = urllib.request.Request(url, headers={"User-Agent": "alma-fnos-builder"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def download(urls: list[str], dest: str) -> None:
    if os.path.exists(dest) and os.path.getsize(dest) > 0:
        return
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    tmp = dest + ".download"
    last = None
    for url in urls:
        log(f"  downloading {url}")
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "alma-fnos-builder"})
            with urllib.request.urlopen(req, timeout=120) as r, open(tmp, "wb") as f:
                shutil.copyfileobj(r, f, length=1 << 20)
            os.replace(tmp, dest)
            return
        except Exception as exc:  # noqa: BLE001
            last = exc
            log(f"  download failed: {exc}")
    raise SystemExit(f"could not download any of {urls}: {last}")


def server_tarball(version: str, arch: str) -> str:
    env = os.environ.get(f"ALMA_SERVER_TARBALL_{arch}")
    if env and os.path.exists(env):
        return env
    cache = os.path.join(BUILD, "cache", f"alma-server-{version}-linux-{arch}.tar.gz")
    rel = SERVER_URL.format(version=version, arch=arch)
    mirror = os.environ.get("ALMA_GH_MIRROR", GH_MIRROR)
    urls = []
    if mirror:
        urls.append(mirror + rel)
    urls.append(rel)
    download(urls, cache)
    return cache


def extract_tar(tar_path: str, dest: str, strip: int = 0, modes: dict | None = None) -> None:
    with tarfile.open(tar_path, "r:*") as tf:
        for m in tf.getmembers():
            parts = m.name.replace("\\", "/").split("/")
            rel = "/".join(parts[strip:])
            if not rel or rel.startswith("..") or rel == ".":
                continue
            out = os.path.join(dest, rel.replace("/", os.sep))
            if m.isdir():
                os.makedirs(out, exist_ok=True)
                continue
            if not m.isfile():
                continue
            os.makedirs(os.path.dirname(out), exist_ok=True)
            src = tf.extractfile(m)
            assert src is not None
            with open(out, "wb") as f:
                shutil.copyfileobj(src, f, length=1 << 20)
            if modes is not None:
                modes[rel] = m.mode & 0o777


def find_fnpack() -> str:
    candidate = os.environ.get("FNPACK_BIN") or shutil.which("fnpack")
    if not candidate:
        for guess in (
            os.path.expanduser("~/.capy/work/dl/fnpack-1.3.4.exe"),
            os.path.expanduser("~/.capy/work/dl/fnpack-1.3.4"),
            "/usr/local/bin/fnpack",
        ):
            if os.path.exists(guess):
                candidate = guess
                break
    if not candidate:
        raise SystemExit("fnpack not found; install it or set FNPACK_BIN.")
    return candidate


def sign_paths() -> tuple[str, str] | None:
    key = os.environ.get("FNOS_SIGN_KEY") or os.path.expanduser("~/.capy/work/fnos-signing/developer.key")
    cert = os.environ.get("FNOS_SIGN_CERT") or os.path.expanduser("~/.capy/work/fnos-signing/developer.crt")
    if os.path.exists(key) and os.path.exists(cert):
        return key, cert
    return None


def render(template_path: str, replacements: dict[str, str]) -> str:
    with open(template_path, encoding="utf-8") as f:
        text = f.read()
    for k, v in replacements.items():
        text = text.replace(k, v)
    return text


def build_arch(arch: str, version: str) -> str:
    spec = ARCHES[arch]
    platform = spec["platform"]
    servers = spec["servers"]
    stage = os.path.join(BUILD, arch + "-full", "stage")
    log(f"== Building offline Alma {version} for fnOS platform={platform} ({', '.join(servers)})")
    if os.path.isdir(stage):
        shutil.rmtree(stage)
    for d in ("app", "cmd", "config", "wizard"):
        os.makedirs(os.path.join(stage, d), exist_ok=True)

    # static files
    for name in ("ICON.PNG", "ICON_256.PNG"):
        shutil.copy2(os.path.join(FNOS, name), os.path.join(stage, name))
    for name in os.listdir(os.path.join(FNOS, "config")):
        shutil.copy2(os.path.join(FNOS, "config", name), os.path.join(stage, "config", name))
    for name in os.listdir(os.path.join(FNOS, "cmd")):
        dst = os.path.join(stage, "cmd", name)
        shutil.copy2(os.path.join(FNOS, "cmd", name), dst)
        os.chmod(dst, 0o755)
    shutil.copytree(os.path.join(FNOS, "app", "ui"), os.path.join(stage, "app", "ui"))
    for f in ("proxy.mjs", "health.mjs"):
        shutil.copy2(os.path.join(FNOS, "app", f), os.path.join(stage, "app", f))
    # domestic agent installer + bundled npm (no npm in the official runtime)
    shutil.copytree(os.path.join(FNOS, "app", "bin"), os.path.join(stage, "app", "bin"))
    for name in os.listdir(os.path.join(stage, "app", "bin")):
        os.chmod(os.path.join(stage, "app", "bin", name), 0o755)
    shutil.copytree(os.path.join(FNOS, "app", "tools"), os.path.join(stage, "app", "tools"))
    # local mirror of the agent install scripts (patched Go server fetches these)
    shutil.copy2(os.path.join(FNOS, "app", "agent-mirror.mjs"), os.path.join(stage, "app", "agent-mirror.mjs"))
    shutil.copytree(os.path.join(FNOS, "app", "agent-scripts"), os.path.join(stage, "app", "agent-scripts"))
    for name in ("npm", "npx"):
        p = os.path.join(stage, "app", "tools", "npm", "bin", name)
        if os.path.exists(p):
            os.chmod(p, 0o755)

    # manifest + ui entry
    manifest = render(
        os.path.join(FNOS, "manifest.tmpl"),
        {"@VERSION@": version, "@PLATFORM@": platform, "@SERVICE_PORT@": str(SERVICE_PORT)},
    )
    with open(os.path.join(stage, "manifest"), "w", encoding="utf-8", newline="\n") as f:
        f.write(manifest)
    ui = render(os.path.join(FNOS, "app", "ui", "config"), {"@SERVICE_PORT@": str(SERVICE_PORT)})
    with open(os.path.join(stage, "app", "ui", "config"), "w", encoding="utf-8", newline="\n") as f:
        f.write(ui)

    # official server release(s) (unmodified), one directory per CPU
    for server_arch in servers:
        server_dir = os.path.join(stage, "app", "server", server_arch)
        os.makedirs(server_dir, exist_ok=True)
        tarball = server_tarball(version, server_arch)
        log(f"  extracting {tarball} -> {server_dir}")
        extract_tar(tarball, server_dir, strip=1)
        # patched Go server (all agents installable from domestic sources)
        patched = os.path.join(BUILD, "patched", f"alma-server-linux-{server_arch}")
        if os.path.exists(patched):
            shutil.copy2(patched, os.path.join(server_dir, "go", "alma-server"))
            log(f"  replaced go/alma-server with patched build ({patched})")

    # fnpack build + signature
    fnpack = find_fnpack()
    os.makedirs(DIST, exist_ok=True)
    cmd = [fnpack, "build", "-d", stage]
    if os.environ.get("FNOS_NO_SIGN") == "1":
        cmd.append("--nosign")
    else:
        pair = sign_paths()
        if pair:
            cmd += ["--key", pair[0], "--cert", pair[1]]
        else:
            log("  WARNING: certificate not found; building unsigned")
            cmd.append("--nosign")
    log("  running " + " ".join(cmd))
    subprocess.run(cmd, cwd=DIST, check=True)

    produced = None
    for name in os.listdir(DIST):
        if name.endswith(".fpk") and name != "alma.fpk":
            continue
        p = os.path.join(DIST, name)
        if name.endswith(".fpk"):
            produced = p
    if not produced:
        raise SystemExit("fnpack did not produce an .fpk in " + DIST)
    final = os.path.join(DIST, f"alma-{version}-{platform}.fpk")
    if os.path.abspath(produced) != os.path.abspath(final):
        os.replace(produced, final)
    size = os.path.getsize(final)
    log(f"  built {final} ({size} bytes / {size / 1048576:.1f} MiB)")
    return final


def main() -> None:
    parser = argparse.ArgumentParser(description="Build complete offline Alma fnOS .fpk packages")
    parser.add_argument("--arch", choices=["x86", "arm", "all"], required=True)
    parser.add_argument("--version", default=os.environ.get("ALMA_VERSION", DEFAULT_VERSION))
    args = parser.parse_args()
    build_arch(args.arch, args.version)


if __name__ == "__main__":
    main()
