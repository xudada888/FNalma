#!/usr/bin/env python3
"""Verify a complete offline Alma fnOS (飞牛 NAS) .fpk.

    python3 fnos/verify.py fnos/dist/alma-0.4.3193-x86.fpk

Checks the fnOS package contract (outer layout, manifest fields/copy,
checksum, lifecycle scripts, config JSON, icons, UI entry, developer
signature, checksums) and the offline payload (official server runtime,
architecture-specific ELF binaries, no bundled agents, registry env).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import struct
import sys
import tarfile
import tempfile

CMD_SCRIPTS = [
    "main",
    "install_init",
    "install_callback",
    "upgrade_init",
    "upgrade_callback",
    "uninstall_init",
    "uninstall_callback",
    "config_init",
    "config_callback",
]
ELF_MACHINE = {0x3E: "x86_64", 0xB7: "aarch64"}


def parse_manifest(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        k, sep, v = line.partition("=")
        if sep:
            out[k.strip()] = v.strip()
    return out


def png_size(data: bytes) -> tuple[int, int]:
    return struct.unpack_from(">II", data, 16)


def has_cjk(s: str) -> bool:
    return any("\u4e00" <= ch <= "\u9fff" for ch in s)


def elf_machine(head: bytes) -> str | None:
    if head[:4] != b"\x7fELF":
        return None
    return ELF_MACHINE.get(struct.unpack_from("<H", head, 18)[0])


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    path = sys.argv[1]
    require_signature = "--unsigned-ok" not in sys.argv
    errors: list[str] = []
    checks: list[str] = []

    def ok(msg: str) -> None:
        checks.append(msg)

    def bad(msg: str) -> None:
        errors.append(msg)

    size = os.path.getsize(path)
    ok(f"package size {size / 1048576:.1f} MiB ({size} bytes)")

    tmp_path: str | None = None
    try:
        with tarfile.open(path, "r:gz") as outer:
            names = outer.getnames()
            top_set = {n.rstrip("/").split("/")[0] for n in names}
            for required in ("app.tgz", "cmd", "config", "ICON.PNG", "ICON_256.PNG", "manifest", "wizard"):
                if required not in top_set:
                    bad(f"missing top-level {required}")
            ok(f"top-level entries: {sorted(top_set)}")

            signed = "META-INF" in top_set
            if require_signature and not signed:
                bad("package is not signed (no META-INF/)")
            if signed:
                meta = sorted(n for n in names if n.startswith("META-INF/") and "/" in n)
                ok("signed package, META-INF entries: " + ", ".join(meta[:10]))
                for want in ("META-INF/signature.json", "META-INF/checksums.json"):
                    try:
                        json.loads(outer.extractfile(want).read())
                    except Exception as exc:  # noqa: BLE001
                        bad(f"{want} is not valid JSON: {exc}")
                try:
                    sums = json.loads(outer.extractfile("META-INF/checksums.json").read())
                    for item in sums.get("files", []):
                        actual = hashlib.sha256(outer.extractfile(item["path"]).read()).hexdigest()
                        if actual != item["sha256"]:
                            bad(f"checksums.json sha256 mismatch for {item['path']}")
                    ok(f"META-INF/checksums.json: {len(sums.get('files', []))} file sha256 hashes match")
                except Exception as exc:  # noqa: BLE001
                    bad(f"could not verify META-INF/checksums.json: {exc}")
                try:
                    cert = outer.extractfile("META-INF/developer.crt").read().decode("utf-8", "replace")
                    if "BEGIN CERTIFICATE" not in cert:
                        bad("META-INF/developer.crt does not look like a certificate")
                except KeyError:
                    bad("META-INF/developer.crt missing")
            else:
                ok("unsigned package (no META-INF/) — local install only")

            manifest_text = outer.extractfile("manifest").read().decode("utf-8")
            m = parse_manifest(manifest_text)
            for f in (
                "appname",
                "version",
                "display_name",
                "desc",
                "source",
                "platform",
                "maintainer",
                "maintainer_url",
                "distributor_url",
                "os_min_version",
                "service_port",
                "desktop_uidir",
                "desktop_applaunchname",
            ):
                if not m.get(f):
                    bad(f"manifest field missing: {f}")
            if m.get("appname") != "alma":
                bad(f"appname {m.get('appname')!r}")
            if not re.fullmatch(r"\d+\.\d+\.\d+", m.get("version", "")):
                bad(f"version not semantic: {m.get('version')!r}")
            if m.get("platform") not in ("x86", "arm", "all"):
                bad(f"platform must be x86, arm or all (got {m.get('platform')!r})")
            if m.get("source") != "thirdparty":
                bad(f"source {m.get('source')!r}")
            if not has_cjk(m.get("desc", "")):
                bad("desc is not Chinese")
            if "alma.now" not in m.get("desc", "") + m.get("distributor_url", ""):
                bad("official site alma.now missing from manifest copy")
            if "yetone" not in m.get("maintainer", "") + m.get("maintainer_url", ""):
                bad("maintainer does not name yetone")
            if "github.com/yetone/alma" not in m.get("maintainer_url", "") + m.get("desc", ""):
                bad("GitHub link to yetone/alma missing")
            if "github.com/yetone/alma-releases" not in m.get("desc", ""):
                bad("alma-releases link missing from desc")
            if m.get("desktop_uidir") != "ui" or m.get("desktop_applaunchname") != "alma.main":
                bad("desktop uidir/applaunch name mismatch")
            ok(
                "manifest: appname=%s version=%s platform=%s service_port=%s maintainer=%s"
                % (m.get("appname"), m.get("version"), m.get("platform"), m.get("service_port"), m.get("maintainer"))
            )

            platform = m.get("platform")
            want_arch = {
                "x86": {"x64": "x86_64"},
                "arm": {"arm64": "aarch64"},
                "all": {"x64": "x86_64", "arm64": "aarch64"},
            }.get(platform, {})

            app_tgz = outer.extractfile("app.tgz")
            tmp = tempfile.NamedTemporaryFile(delete=False)
            tmp_path = tmp.name
            shutil.copyfileobj(app_tgz, tmp, length=1 << 20)
            tmp.close()
            h = hashlib.md5()
            with open(tmp_path, "rb") as fh:
                for chunk in iter(lambda: fh.read(1 << 20), b""):
                    h.update(chunk)
            if m.get("checksum") != h.hexdigest():
                bad(f"manifest checksum {m.get('checksum')} != md5(app.tgz) {h.hexdigest()}")
            else:
                ok(f"manifest checksum = md5(app.tgz) = {h.hexdigest()}")

            for script in CMD_SCRIPTS:
                try:
                    info = outer.getmember(f"cmd/{script}")
                except KeyError:
                    bad(f"missing cmd/{script}")
                    continue
                raw = outer.extractfile(info).read()
                if not raw.strip():
                    bad(f"cmd/{script} is empty")
                if not raw.startswith(b"#!"):
                    bad(f"cmd/{script} has no shebang")
            ok("cmd scripts present with shebang: " + ", ".join(CMD_SCRIPTS))

            priv = json.loads(outer.extractfile("config/privilege").read())
            if priv.get("defaults", {}).get("run-as") != "package":
                bad("config/privilege is not run-as package")
            json.loads(outer.extractfile("config/resource").read())
            ok("config/privilege and config/resource valid JSON; run-as=package")

            for icon, expected in (("ICON.PNG", (64, 64)), ("ICON_256.PNG", (256, 256))):
                data = outer.extractfile(icon).read()
                if data[:8] != b"\x89PNG\r\n\x1a\n":
                    bad(f"{icon} is not a PNG")
                if png_size(data) != expected:
                    bad(f"{icon} is {png_size(data)}, expected {expected}")
                if len(data) > 1024 * 1024:
                    bad(f"{icon} exceeds 1 MiB")
            ok("ICON.PNG 64x64 and ICON_256.PNG 256x256 are PNG, under 1 MiB")

            with tarfile.open(tmp_path, mode="r:gz") as app:
                app_names = set(app.getnames())
                roots = sorted({n.split("/")[0] for n in app_names if n})
                ok(f"app.tgz roots: {roots}")
                for required in (
                    "server",
                    "ui",
                    "config",
                    "proxy.mjs",
                    "health.mjs",
                    "bin/alma-agents",
                    "bin/alma-agents.mjs",
                    "tools/npm/bin/npm-cli.js",
                    "tools/npm/bin/npx-cli.js",
                    "tools/npm/package.json",
                    "agent-mirror.mjs",
                    "agent-scripts/claude.sh",
                    "agent-scripts/codex.sh",
                    "agent-scripts/pi.sh",
                    "agent-scripts/omp.sh",
                    "agent-scripts/amp.sh",
                    "agent-scripts/opencode.sh",
                    "agent-scripts/grok.sh",
                    "agent-scripts/devin.sh",
                    "agent-scripts/hermes.sh",
                    "agent-scripts/agy.sh",
                ):
                    if required not in roots and required not in app_names:
                        bad(f"app.tgz missing {required}")
                for server_arch in want_arch:
                    for required in (
                        f"server/{server_arch}/bin/alma-server",
                        f"server/{server_arch}/runtime/node",
                        f"server/{server_arch}/go/alma-server",
                        f"server/{server_arch}/lib/server.mjs",
                        f"server/{server_arch}/resources/web/index.html",
                    ):
                        if required not in app_names:
                            bad(f"app.tgz missing {required}")
                for entry in sorted(roots):
                    if entry == "server":
                        continue
                    if entry.startswith("server"):
                        bad(f"unexpected server path in app.tgz: {entry}")
                bundled = sorted({n.split("/")[1] for n in app_names if n.startswith("server/") and len(n.split("/")) > 2})
                if sorted(want_arch) != bundled:
                    bad(f"app.tgz server architectures {bundled} != expected {sorted(want_arch)} for platform={platform}")
                ok(f"app.tgz server architectures: {bundled} (platform={platform})")

                agent_entries = sorted(n for n in app_names if n == "agents" or n.startswith("agents/"))
                if agent_entries:
                    bad(f"app.tgz must not bundle agents (found {len(agent_entries)} entries, e.g. {agent_entries[:3]})")
                else:
                    ok("app.tgz contains no bundled agents (installed from Alma UI)")

                ui = json.loads(app.extractfile("ui/config").read().decode("utf-8"))
                for entry_id, entry in ui.get(".url", {}).items():
                    if not entry_id.startswith(m["appname"]):
                        bad(f"entry id {entry_id} does not start with appname")
                    if entry.get("port") != m.get("service_port"):
                        bad(f"entry {entry_id} port {entry.get('port')} != manifest service_port {m.get('service_port')}")
                    if entry.get("type") not in ("iframe", "url"):
                        bad(f"entry {entry_id} bad type")
                    ok(f"ui entry {entry_id}: type={entry.get('type')} port={entry.get('port')} url={entry.get('url')}")

                for server_arch, want_elf in want_arch.items():
                    head = app.extractfile(f"server/{server_arch}/runtime/node").read(64)
                    if elf_machine(head) != want_elf:
                        bad(f"server/{server_arch}/runtime/node ELF machine {elf_machine(head)}, expected {want_elf}")
                    else:
                        ok(f"server/{server_arch}/runtime/node is {want_elf}")
                    go_head = app.extractfile(f"server/{server_arch}/go/alma-server").read(64)
                    if elf_machine(go_head) != want_elf:
                        bad(f"server/{server_arch}/go/alma-server ELF machine {elf_machine(go_head)}, expected {want_elf}")
                    else:
                        ok(f"server/{server_arch}/go/alma-server is {want_elf}")

                main_sh = outer.extractfile("cmd/main").read().decode("utf-8", "replace")
                if "chmod" not in main_sh:
                    bad("cmd/main does not restore executable bits (fnpack on Windows stores 0666)")
                for marker in ("chmod -R go-w", "TRIM_APPVER"):
                    if marker not in main_sh:
                        bad(f"cmd/main prepare() missing required hardening: {marker}")
                # prepare() must cover every binary the start path runs.
                for path_marker in (
                    "$SERVER_DIR/bin/alma-server",
                    "$NODE",
                    "$SERVER_DIR/go/alma-server",
                    "$SERVER_DIR/resources/bun/bun",
                    "$SERVER_DIR/resources/uv/uv",
                    "$SERVER_DIR/resources/rtk/rtk",
                    "$SERVER_DIR/resources/lark-cli/lark-cli",
                    "$SERVER_DIR/resources/cli/alma",
                ):
                    if path_marker not in main_sh:
                        bad(f"cmd/main prepare() does not chmod {path_marker}")
                if "server/runtime" not in main_sh and "SERVER_DIR" not in main_sh:
                    bad("cmd/main does not reference the bundled server")
                if 'prepare || return 1' not in main_sh:
                    bad("cmd/main does not abort when prepare() fails")
                ok("cmd/main prepare(): per-TRIM_APPVER marker, go-w, chmods every server binary, aborts on failure")
                if "agent-mirror" not in main_sh:
                    bad("cmd/main does not start the local agent install-script mirror")
                for server_arch in want_arch:
                    go_blob = app.extractfile(f"server/{server_arch}/go/alma-server").read()
                    if b"127.0.0.1:23003/install/" not in go_blob:
                        bad(f"server/{server_arch}/go/alma-server is not the patched build (no local agent mirror URL)")
                ok("Go server carries the patched AgentRecipes pointing at the local agent-script mirror")
                for marker in ("uname -m", "x86_64", "aarch64", "server/${SERVER_ARCH"):
                    if marker not in main_sh:
                        bad(f"cmd/main does not select the runtime by CPU architecture (missing {marker})")
                ok("cmd/main selects server/<arch> from uname -m (x86_64->x64, aarch64->arm64)")
                if "agents/node_modules" in main_sh or "agents/bin" in main_sh:
                    bad("cmd/main prepare() still chmods bundled agents, which are no longer shipped")
                for marker in ("registry.npmmirror.com", "NPM_CONFIG_REGISTRY"):
                    if marker not in main_sh:
                        bad(f"cmd/main does not export the npmmirror registry for agent installs: {marker}")
                ok("cmd/main exports NPM_CONFIG_REGISTRY=https://registry.npmmirror.com for UI agent installs")
                for marker in ("NPM_CONFIG_PREFIX", "NPM_CONFIG_PREFIX/bin", "tools/npm/bin", "bin/alma-agents"):
                    if marker not in main_sh:
                        bad(f"cmd/main does not wire the bundled npm / alma-agents installer: {marker}")
                if "alma-agents" not in app_names and "bin/alma-agents" not in app_names:
                    bad("app.tgz missing bin/alma-agents")
                ok("bundled npm + alma-agents helper are on PATH via cmd/main (npm/npx for ACP agents too)")

                for big in ("bootstrap.sh",):
                    if big in app_names:
                        bad(f"full offline package should not contain {big}")
    finally:
        if tmp_path:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass

    for c in checks:
        print("  OK  ", c)
    for e in errors:
        print("  FAIL", e)
    print(f"RESULT {'PASS' if not errors else 'FAIL'} — {path}")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
