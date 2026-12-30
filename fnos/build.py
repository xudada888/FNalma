#!/usr/bin/env python3
"""Build a complete offline Alma fnOS (飞牛 NAS) .fpk for one architecture.

    python3 fnos/build.py --arch x86
    python3 fnos/build.py --arch arm

The package contains the official, unmodified alma-server Linux release for
the chosen architecture plus every agent Alma officially supports (its
node_modules and native CLIs), so the NAS needs no network after install.
Two packages are produced (platform=x86 and platform=arm); pick the one for
the NAS CPU. Both are signed with the fnOS developer certificate.

Output: fnos/dist/alma-<version>-<x86|arm>.fpk

Environment:
    NPM_REGISTRY        npm registry used to install agents (default https://registry.npmmirror.com)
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
DEFAULT_VERSION = "0.4.3193"
NPM_REGISTRY = "https://registry.npmmirror.com"
GH_MIRROR = "https://ghproxy.net/"
SERVER_URL = "https://github.com/yetone/alma-releases/releases/download/v{version}/alma-server-{version}-linux-{arch}.tar.gz"

ARCHES = {
    "x86": {"platform": "x86", "server": "x64", "cpu": "x64"},
    "arm": {"platform": "arm", "server": "arm64", "cpu": "arm64"},
}

# bin wrappers written into agents/bin
NODE_BINS = {
    "acp-extension-claude": "acp-extension-claude/dist/index.js",
    "codex-acp": "@agentclientprotocol/codex-acp/dist/index.js",
    "gemini": "@google/gemini-cli/bundle/gemini.js",
    "commandcode": "command-code/dist/index.mjs",
    "command-code": "command-code/dist/index.mjs",
    "dsh": "@deepseek-ai/dsh/lib/bin.js",
    "agy-acp": "agy-acp/dist/main.js",
    "pi-acp": "pi-acp/dist/index.js",
    "pi": "@earendil-works/pi-coding-agent/dist/bundle/cli.js",
    "omp": "@oh-my-pi/pi-coding-agent/dist/cli.js",
    "codex": "@openai/codex/bin/codex.js",
    "grok": "@xai-official/grok/bin/grok",
}

NATIVE_BINS = {
    "claude": "@anthropic-ai/claude-code-linux-{cpu}/claude",
    "amp": "@ampcode/cli-linux-{cpu}/amp",
    "opencode": "opencode-linux-{cpu}/bin/opencode",
}

# packages npm skips on Windows because their libc is only known on Linux
LIBC_PACKAGES = [
    ("@anthropic-ai/claude-code-linux-{cpu}", "@anthropic-ai/claude-code"),
    ("@ampcode/cli-linux-{cpu}", "@ampcode/cli"),
]

NATIVE_DOWNLOADS = {
    "agy": {
        "binary": "antigravity",
        "manifest": {
            "x64": "https://antigravity-cli-auto-updater-974169037036.us-central1.run.app/manifests/linux_amd64.json",
            "arm64": "https://antigravity-cli-auto-updater-974169037036.us-central1.run.app/manifests/linux_arm64.json",
        },
    },
    "devin": {
        "binary": "devin",
        "manifest": "https://static.devin.ai/cli/current/manifest.json",
        "platform": {"x64": "x86_64-unknown-linux", "arm64": "aarch64-unknown-linux"},
    },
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


def find_npm() -> str:
    npm = shutil.which("npm")
    if not npm:
        # the previous build ran Node from a local download
        guess = os.path.expanduser("~/.capy/work/node/node-v22.12.0-win-x64")
        for cand in (os.path.join(guess, "npm.cmd"), os.path.join(guess, "npm")):
            if os.path.exists(cand):
                return cand
        raise SystemExit("npm was not found on PATH")
    return npm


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


def load_agent_versions() -> dict[str, str]:
    lock = os.path.join(FNOS, "agents-lock.json")
    if os.path.exists(lock):
        with open(lock, encoding="utf-8") as f:
            return json.load(f)
    raise SystemExit("fnos/agents-lock.json missing; run a build to resolve latest versions first")


def install_agents(cpu: str, agents_dir: str, versions: dict[str, str]) -> None:
    marker = os.path.join(agents_dir, ".installed-" + cpu)
    if os.path.exists(marker):
        log(f"  agents already installed in {agents_dir}")
        return
    os.makedirs(agents_dir, exist_ok=True)
    with open(os.path.join(agents_dir, "package.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump({"name": "alma-fnos-agents", "private": True, "dependencies": versions}, f, indent=2)

    npm = find_npm()
    registry = os.environ.get("NPM_REGISTRY", NPM_REGISTRY)
    log(f"  npm install ({cpu}) from {registry} into {agents_dir}")
    subprocess.run(
        [
            npm,
            "install",
            "--registry",
            registry,
            "--os=linux",
            f"--cpu={cpu}",
            "--ignore-scripts",
            "--no-audit",
            "--no-fund",
            "--loglevel=error",
        ],
        cwd=agents_dir,
        check=True,
    )
    node_modules = os.path.join(agents_dir, "node_modules")
    for tmpl, parent in LIBC_PACKAGES:
        pkg = tmpl.format(cpu=cpu)
        pkg_dir = os.path.join(node_modules, *pkg.split("/"))
        if os.path.isdir(pkg_dir) and os.listdir(pkg_dir):
            continue
        version = versions.get(parent)
        spec = f"{pkg}@{version}" if version else pkg
        log(f"  npm pack {spec}")
        pack = subprocess.run(
            [npm, "pack", "--registry", registry, "--loglevel=error", spec],
            cwd=agents_dir,
            check=True,
            capture_output=True,
            text=True,
        )
        tgz = pack.stdout.strip().splitlines()[-1].strip()
        shutil.rmtree(pkg_dir, ignore_errors=True)
        extract_tar(os.path.join(agents_dir, tgz), pkg_dir, strip=1)
        os.remove(os.path.join(agents_dir, tgz))
    open(marker, "w").close()


def copy_or_fetch_native(cpu: str, agents_dir: str) -> None:
    """agy / devin native CLIs: reuse old cache if present, else download."""
    native_dest = os.path.join(agents_dir, "native")
    old_root = os.path.join(BUILD, "agents", cpu, "native")
    os.makedirs(native_dest, exist_ok=True)
    for name, spec in NATIVE_DOWNLOADS.items():
        dest_dir = os.path.join(native_dest, name)
        dest = os.path.join(dest_dir, name)
        if os.path.exists(dest):
            continue
        cached = os.path.join(old_root, name, name)
        if os.path.exists(cached):
            log(f"  reusing cached {name} ({cpu})")
            os.makedirs(dest_dir, exist_ok=True)
            shutil.copy2(cached, dest)
            continue
        manifest_url = spec["manifest"]
        if isinstance(manifest_url, dict):
            manifest_url = manifest_url[cpu]
        try:
            info = http_json(manifest_url)
            url = info["platforms"][spec["platform"][cpu]]["url"] if "platforms" in info else info["url"]
            tgz = os.path.join(dest_dir, name + ".tar.gz")
            os.makedirs(dest_dir, exist_ok=True)
            download([url], tgz)
            tmp_dir = os.path.join(dest_dir, "extract")
            shutil.rmtree(tmp_dir, ignore_errors=True)
            os.makedirs(tmp_dir)
            extract_tar(tgz, tmp_dir)
            wanted = spec.get("binary", name)
            found = None
            for root, _dirs, files in os.walk(tmp_dir):
                if wanted in files:
                    found = os.path.join(root, wanted)
                    break
            if found:
                shutil.move(found, dest)
            shutil.rmtree(tmp_dir, ignore_errors=True)
            os.remove(tgz)
        except Exception as exc:  # noqa: BLE001
            log(f"  WARNING: could not fetch native agent {name}: {exc}")


def write_wrappers(cpu: str, agents_dir: str) -> None:
    bin_dir = os.path.join(agents_dir, "bin")
    os.makedirs(bin_dir, exist_ok=True)
    for name, rel in NODE_BINS.items():
        with open(os.path.join(bin_dir, name), "w", encoding="utf-8", newline="\n") as f:
            f.write(
                "#!/bin/sh\n"
                'here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)\n'
                f'exec "$here/../../server/runtime/node" "$here/../node_modules/{rel}" "$@"\n'
            )
    for name, rel in NATIVE_BINS.items():
        with open(os.path.join(bin_dir, name), "w", encoding="utf-8", newline="\n") as f:
            f.write(
                "#!/bin/sh\n"
                'here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)\n'
                f'exec "$here/../node_modules/{rel.format(cpu=cpu)}" "$@"\n'
            )
    for name in NATIVE_DOWNLOADS:
        if os.path.exists(os.path.join(agents_dir, "native", name, name)):
            with open(os.path.join(bin_dir, name), "w", encoding="utf-8", newline="\n") as f:
                f.write(
                    "#!/bin/sh\n"
                    'here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)\n'
                    f'exec "$here/../native/{name}/{name}" "$@"\n'
                )


def render(template_path: str, replacements: dict[str, str]) -> str:
    with open(template_path, encoding="utf-8") as f:
        text = f.read()
    for k, v in replacements.items():
        text = text.replace(k, v)
    return text


def build_arch(arch: str, version: str) -> str:
    spec = ARCHES[arch]
    cpu = spec["cpu"]
    platform = spec["platform"]
    stage = os.path.join(BUILD, arch + "-full", "stage")
    log(f"== Building complete offline Alma {version} for fnOS {platform} ({cpu})")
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

    # official server release (unmodified)
    server_dir = os.path.join(stage, "app", "server")
    os.makedirs(server_dir, exist_ok=True)
    tarball = server_tarball(version, spec["server"])
    log(f"  extracting {tarball}")
    extract_tar(tarball, server_dir, strip=1)

    # agents
    versions = load_agent_versions()
    agents_dir = os.path.join(BUILD, "agents-" + version, cpu)
    install_agents(cpu, agents_dir, versions)
    copy_or_fetch_native(cpu, agents_dir)
    write_wrappers(cpu, agents_dir)
    shutil.copytree(agents_dir, os.path.join(stage, "app", "agents"), dirs_exist_ok=True)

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
    parser.add_argument("--arch", choices=["x86", "arm"], required=True)
    parser.add_argument("--version", default=os.environ.get("ALMA_VERSION", DEFAULT_VERSION))
    args = parser.parse_args()
    build_arch(args.arch, args.version)


if __name__ == "__main__":
    main()
