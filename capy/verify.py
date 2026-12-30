#!/usr/bin/env python3
"""Capy 飞牛 fnOS .fpk 交付前校验（按 fnos-fpk 技能第 6 节逐项断言）。

用法：python3 verify.py dist/capy-0.14.1.fpk
退出码：0 全部通过；1 有失败项（逐条打印）。
"""

import hashlib
import io
import json
import os
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

REQUIRED_CMD = [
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

REQUIRED_MANIFEST = [
    "appname",
    "version",
    "display_name",
    "desc",
    "source",
    "platform",
    "maintainer",
    "maintainer_url",
    "os_min_version",
    "desktop_uidir",
    "desktop_applaunchname",
    "ctl_stop",
    "checkport",
    "checksum",
]

EM_X86_64 = 62
EM_AARCH64 = 183

# 宿主（fnOS，Debian 12 系）确定自有的加载器与 C/C++ 运行库，绝不打包
HOST_EXCLUDE = {
    "ld-linux-x86-64.so.2", "ld-linux-aarch64.so.1", "ld-linux.so.2",
    "libc.so.6", "libm.so.6", "libdl.so.2", "libpthread.so.0", "librt.so.1",
    "libresolv.so.2", "libutil.so.1", "libgcc_s.so.1", "libstdc++.so.6",
}

REVIEW_NOTE_REQUIRED = [
    "Capy", "https://capy.ai", "x86_64 与 ARM64", "run-as=package", "23000",
    "127.0.0.1", "随机 8 位密码", "TRIM_PKGHOME/data", "验证步骤", "真机验证：待完成",
    "wusudewu/capy-zh-patch",
]
ZH_NOTICE = "界面汉化运行时与词典来自社区项目 wusudewu/capy-zh-patch（MIT），仅做适配，非官方补丁。"

results = []


def check(name, ok, detail=""):
    results.append((bool(ok), name, detail))
    print(("PASS  " if ok else "FAIL  ") + name + (f"  [{detail}]" if detail else ""))
    return bool(ok)


def png_size(data: bytes):
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    w, h = struct.unpack(">II", data[16:24])
    return w, h


def elf_machine(data: bytes):
    if len(data) < 20 or data[:4] != b"\x7fELF":
        return None
    if data[5] != 1:
        return None
    return struct.unpack("<H", data[18:20])[0]


def elf_dyn_needed_soname(data: bytes):
    """返回 (DT_NEEDED 列表, DT_SONAME 或 None)；非 ELF/解析失败返回 None。"""
    if len(data) < 64 or data[:4] != b"\x7fELF":
        return None
    is64 = data[4] == 2
    le = data[5] == 1
    e = "<" if le else ">"
    try:
        if is64:
            e_shoff, = struct.unpack_from(e + "Q", data, 0x28)
            e_shentsize, e_shnum = struct.unpack_from(e + "HH", data, 0x3A)
        else:
            e_shoff, = struct.unpack_from(e + "I", data, 0x20)
            e_shentsize, e_shnum = struct.unpack_from(e + "HH", data, 0x2E)
        if e_shoff == 0 or e_shnum == 0:
            return None
        shs = []
        for i in range(e_shnum):
            off = e_shoff + i * e_shentsize
            if is64:
                vals = struct.unpack_from(e + "IIQQQQIIQQ", data, off)
            else:
                vals = struct.unpack_from(e + "IIIIIIIIII", data, off)
            shs.append(vals)
        needed, soname = [], None
        for sh in shs:
            typ, offset, size, link, entsize = sh[1], sh[4], sh[5], sh[6], sh[9]
            if typ != 6:  # SHT_DYNAMIC
                continue
            strtab_off = shs[link][4]
            entsz = 16 if is64 else 8
            n = 0
            while n + entsz <= size:
                o = offset + n
                if is64:
                    tag, val = struct.unpack_from(e + "qQ", data, o)
                else:
                    tag, val = struct.unpack_from(e + "iI", data, o)
                if tag == 0:
                    break
                if tag == 1:  # DT_NEEDED
                    end = data.find(b"\0", strtab_off + val)
                    needed.append(data[strtab_off + val:end].decode("utf-8", "replace"))
                elif tag == 14:  # DT_SONAME
                    end = data.find(b"\0", strtab_off + val)
                    soname = data[strtab_off + val:end].decode("utf-8", "replace")
                n += entsz
            break
        return needed, soname
    except Exception:
        return None


def parse_manifest(text: str):
    out = {}
    for line in text.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def check_dependency_closure(app, app_names, tmp: Path):
    """从 app.tgz 实算依赖闭包：capy tar.xz + 全部 deb 解出后，所有 ELF 的
    DT_NEEDED 必须被（deb 提供 / 包内自带 / 宿主自有）三者之一满足。"""
    import lzma
    import subprocess

    deb_root = tmp / "closure-debs"
    deb_root.mkdir()
    deb_paths = {a: [] for a in ("amd64", "arm64")}
    for n in app_names:
        m = app.getmember(n)
        if not m.isfile():
            continue
        base = n.rsplit("/", 1)[-1]
        if n.endswith(".deb"):
            for arch in ("amd64", "arm64"):
                if f"payload/debs/{arch}/" in n:
                    dest = deb_root / base
                    dest.write_bytes(app.extractfile(m).read())
                    deb_paths[arch].append(dest)
                    break

    def scan(base: Path):
        provided, present, needed_by = {}, set(), {}
        for dp, dn, fn in os.walk(base):
            for f in fn:
                p = Path(dp) / f
                try:
                    data = p.read_bytes()
                except OSError:
                    continue
                if data[:4] != b"\x7fELF":
                    continue
                r = elf_dyn_needed_soname(data)
                if r is None:
                    continue
                needed, soname = r
                if soname:
                    provided[soname] = p
                present.add(f)
                for lib in needed:
                    needed_by.setdefault(lib, set()).add(p)
        return provided, present, needed_by

    def find_tar(name_suffix):
        for n in app_names:
            if n == name_suffix or n.endswith("/" + name_suffix):
                return n
        return None

    for tag, debarch in (("x64", "amd64"),):
        capy_name = find_tar(f"runtime/payload/capy-{tag}.tar.xz")
        capy_dir = tmp / f"closure-capy-{tag}"
        if not capy_name:
            check(f"闭包实算（{debarch}）：capy-{tag}.tar.xz 存在", False)
            continue
        capy_dir.mkdir()
        try:
            with lzma.open(app.extractfile(capy_name), "rb") as fh:
                with tarfile.open(fileobj=fh, mode="r|") as tf:
                    tf.extractall(capy_dir)
        except Exception as exc:
            check(f"闭包实算（{debarch}）：capy tar.xz 可解", False, str(exc)[:80])
            continue
        sys_dir = tmp / f"closure-sysroot-{debarch}"
        sys_dir.mkdir()
        bad_debs = []
        for deb in deb_paths[debarch]:
            r = subprocess.run([sys.executable, str(PROJ_TOOLS_DEB_EXTRACT), str(deb), str(sys_dir)],
                               capture_output=True, text=True)
            if r.returncode != 0:
                bad_debs.append(deb.name)
        check(f"闭包实算（{debarch}）：deb 全部可解", not bad_debs, ", ".join(bad_debs[:3]))

        capy_provided, capy_present, capy_by = scan(capy_dir)
        sys_provided, sys_present, sys_by = scan(sys_dir)
        required = set(capy_by) | set(sys_by)
        provided = set(sys_provided) | set(capy_provided) | set(capy_present)
        missing = sorted(lib for lib in required
                         if lib not in provided and lib not in HOST_EXCLUDE)
        src = {lib: sorted(os.path.relpath(p, tmp).replace("\\", "/")
                           for p in (capy_by.get(lib, set()) | sys_by.get(lib, set())))[:2]
               for lib in missing}
        check(f"依赖闭包零缺失（{debarch}，实算 {len(required)} 个 soname）", not missing,
              "; ".join(f"{lib}<-{','.join(src.get(lib, []))}" for lib in missing[:6]))
        shutil.rmtree(capy_dir, ignore_errors=True)
        shutil.rmtree(sys_dir, ignore_errors=True)
    shutil.rmtree(deb_root, ignore_errors=True)


PROJ_TOOLS_DEB_EXTRACT = str(Path(__file__).resolve().parent / "app" / "runtime" / "deb_extract.py")


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: verify.py <file.fpk>", file=sys.stderr)
        return 2
    fpk = Path(sys.argv[1])
    if not check("fpk 文件存在", fpk.is_file(), str(fpk)):
        return 1

    tmp = Path(tempfile.mkdtemp(prefix="capy-verify-"))
    try:
        return run_checks(fpk, tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def run_checks(fpk: Path, tmp: Path) -> int:
    # ---- 外层 tar ----
    try:
        outer = tarfile.open(fpk, "r:gz")
    except Exception as exc:
        check("外层是合法 tar.gz", False, str(exc))
        return 1
    check("外层是合法 tar.gz", True)

    names = outer.getnames()
    members = {m.name: m for m in outer.getmembers()}

    required_outer = [
        "manifest",
        "app.tgz",
        "ICON.PNG",
        "ICON_256.PNG",
        "config/privilege",
        "config/resource",
        "META-INF/signature.json",
        "META-INF/checksums.json",
        "META-INF/developer.crt",
    ] + [f"cmd/{s}" for s in REQUIRED_CMD]
    missing = [n for n in required_outer if n not in names]
    check("外层文件齐全（manifest/app.tgz/图标/config/META-INF/9 个生命周期脚本）", not missing, ", ".join(missing))

    bad_files = [n for n in names if not (n in ("META-INF", "cmd", "config", "wizard") or n.startswith(("cmd/", "config/", "wizard/", "META-INF/"))) 
                 and n not in ("manifest", "app.tgz", "ICON.PNG", "ICON_256.PNG")]
    check("不含多余构建产物（外层）", not bad_files, ", ".join(bad_files))

    # ---- manifest ----
    manifest_text = outer.extractfile("manifest").read().decode("utf-8")
    man = parse_manifest(manifest_text)
    missing_fields = [k for k in REQUIRED_MANIFEST if not man.get(k)]
    check("manifest 字段齐全", not missing_fields, ", ".join(missing_fields))
    check("manifest appname=capy", man.get("appname") == "capy", man.get("appname", ""))
    check("manifest source=thirdparty", man.get("source") == "thirdparty", man.get("source", ""))
    check("manifest platform=x86（x86_64 单架构）", man.get("platform") == "x86", man.get("platform", ""))
    check("manifest ctl_stop=true", man.get("ctl_stop") == "true", man.get("ctl_stop", ""))
    check("manifest maintainer=Capy", man.get("maintainer") == "Capy", man.get("maintainer", ""))
    check("manifest maintainer_url=https://capy.ai/download", man.get("maintainer_url") == "https://capy.ai/download", man.get("maintainer_url", ""))
    check("manifest distributor=许大大", man.get("distributor") == "许大大", man.get("distributor", ""))
    check("manifest 不声明 service_port（不暴露裸端口，走统一网关）", not man.get("service_port"), man.get("service_port", ""))
    check("manifest checkport=false", man.get("checkport") == "false", man.get("checkport", ""))
    check("manifest desc 含中文与原作者/官网", "原创作者：Capy" in man.get("desc", "") and "https://capy.ai" in man.get("desc", ""))
    ver = man.get("version", "")
    try:
        parts = [int(x) for x in ver.split(".")]
        ver_ok = len(parts) == 3 and all(p >= 0 for p in parts)
    except Exception:
        ver_ok = False
    check("manifest version 为 x.y.z", ver_ok, ver)
    check("文件名版本与 manifest 一致", ver in fpk.name, f"{fpk.name} vs {ver}")

    app_bytes = outer.extractfile("app.tgz").read()
    app_md5 = hashlib.md5(app_bytes).hexdigest()
    check("manifest checksum == md5(app.tgz)", man.get("checksum", "").lower() == app_md5, f"{man.get('checksum','')[:12]} vs {app_md5[:12]}")

    # ---- META-INF 校验和 ----
    checksums = json.loads(outer.extractfile("META-INF/checksums.json").read().decode())
    files = checksums.get("files") or []
    cs_bad = []
    for item in files:
        p = item.get("path")
        try:
            data = outer.extractfile(p).read()
        except Exception:
            cs_bad.append(p + "(missing)")
            continue
        if hashlib.sha256(data).hexdigest() != item.get("sha256"):
            cs_bad.append(p)
    check(f"checksums.json 的 sha256 与包内文件一致（{len(files)} 项）", len(files) > 0 and not cs_bad, ", ".join(cs_bad))
    sig = json.loads(outer.extractfile("META-INF/signature.json").read().decode())
    check("signature.json 含 RSA-SHA256 签名", sig.get("algorithm") == "RSA-SHA256" and bool(sig.get("signature")))
    crt = outer.extractfile("META-INF/developer.crt").read()
    check("developer.crt 为 PEM 证书", b"BEGIN CERTIFICATE" in crt)

    # ---- 生命周期脚本：模式、LF、bash -n ----
    mode_bad = []
    crlf_bad = []
    for s in REQUIRED_CMD:
        m = members.get(f"cmd/{s}")
        if m is None:
            continue
        if (m.mode & 0o111) != 0o111:
            mode_bad.append(f"cmd/{s}:{oct(m.mode)}")
        data = outer.extractfile(m).read()
        if b"\r" in data:
            crlf_bad.append(f"cmd/{s}")
    check("9 个生命周期脚本外层 tar 模式 0755", not mode_bad, ", ".join(mode_bad))
    check("cmd/* 全部 LF 行尾", not crlf_bad, ", ".join(crlf_bad))
    dir_bad = [m.name for m in outer.getmembers() if m.isdir() and (m.mode & 0o777) != 0o755]
    check("外层目录模式 0755", not dir_bad, ", ".join(dir_bad))

    cmd_dir = tmp / "cmd"
    cmd_dir.mkdir()
    for s in REQUIRED_CMD:
        m = members.get(f"cmd/{s}")
        if m:
            (cmd_dir / s).write_bytes(outer.extractfile(m).read())

    # ---- config ----
    for name in ("config/privilege", "config/resource"):
        try:
            obj = json.loads(outer.extractfile(name).read().decode("utf-8"))
            ok = isinstance(obj, dict)
        except Exception as exc:
            obj, ok = None, False
            check(f"{name} 是合法 JSON", False, str(exc))
            continue
        check(f"{name} 是合法 JSON", ok)
        if name == "config/privilege":
            run_as = obj.get("defaults", {}).get("run-as")
            check("privilege run-as=package（非 root 运行）", run_as == "package", str(run_as))

    # ---- 图标 ----
    for name, expect in (("ICON.PNG", 64), ("ICON_256.PNG", 256)):
        m = members.get(name)
        if not m:
            continue
        data = outer.extractfile(m).read()
        size = png_size(data)
        check(f"{name} 为 {expect}x{expect} PNG 且 <1MB", size == (expect, expect) and len(data) < 1024 * 1024, f"{size} {len(data)}B")

    # ---- app.tgz ----
    app_path = tmp / "app.tgz"
    app_path.write_bytes(app_bytes)
    try:
        app = tarfile.open(app_path, "r:gz")
        app_names = app.getnames()
    except Exception as exc:
        check("app.tgz 是合法 tar.gz", False, str(exc))
        return summarize()
    check("app.tgz 是合法 tar.gz", True)

    def find_app(name_suffix):
        for n in app_names:
            if n == name_suffix or n.endswith("/" + name_suffix):
                return n
        return None

    junk = [n for n in app_names if "__pycache__" in n or n.endswith(".pyc") or n.endswith(".DS_Store")]
    check("app.tgz 不含构建垃圾（__pycache__/.pyc/.DS_Store）", not junk, ", ".join(junk[:5]))
    arm_left = [n for n in app_names if "arm64" in n or "aarch64" in n]
    check("x86 单架构包不含 arm64 载荷", not arm_left, ", ".join(arm_left[:3]))
    fcitx_debs = [n for n in app_names if "debs/amd64/" in n and n.endswith(".deb") and "/fcitx" in "/" + n.rsplit("/", 1)[-1][:0] + n]
    fcitx_names = [n.rsplit("/", 1)[-1] for n in app_names if "debs/amd64/" in n and n.endswith(".deb")]
    check("含 fcitx 中文输入法 deb（fcitx/pinyin/gtk3）", any(x.startswith("fcitx_") for x in fcitx_names) and any(x.startswith("fcitx-pinyin_") for x in fcitx_names) and any(x.startswith("fcitx-frontend-gtk3_") for x in fcitx_names))
    check("app.tgz 含 run-capy.sh / restart-capy.sh", any(n.endswith("gui/run-capy.sh") for n in app_names) and any(n.endswith("gui/restart-capy.sh") for n in app_names))

    # ui/config
    cfg_name = find_app("ui/config")
    if not cfg_name:
        check("app.tgz 内含 ui/config 入口配置", False)
    else:
        cfg = json.loads(app.extractfile(cfg_name).read().decode("utf-8"))
        entry_id = man.get("desktop_applaunchname", "")
        entries = cfg.get(".url", {})
        entry = entries.get(entry_id)
        check("ui/config 入口 id 与 desktop_applaunchname 一致", entry is not None, entry_id)
        if entry:
            appname = man.get("appname", "")
            check("入口 id 以 appname 为前缀", entry_id.startswith(appname + "."), entry_id)
            check("入口 type=iframe", entry.get("type") == "iframe", str(entry.get("type")))
            check("统一网关入口 gatewayPrefix=/app/capy", entry.get("gatewayPrefix") == f"/app/{appname}", str(entry.get("gatewayPrefix")))
            check("统一网关入口 gatewaySocket=app.sock", entry.get("gatewaySocket") == "app.sock", str(entry.get("gatewaySocket")))
            check("入口 url 指向网关前缀", entry.get("url") == f"/app/{appname}", str(entry.get("url")))
            check("入口 allUsers=true", entry.get("allUsers") is True, str(entry.get("allUsers")))

    # app.tgz 内脚本：LF + bash -n
    sh_dir = tmp / "scripts"
    sh_dir.mkdir()
    script_paths = []
    for n in app_names:
        m = app.getmember(n)
        if not m.isfile():
            continue
        if n.endswith(".sh") or n.endswith(".py") or "/gui/" in n and n.rsplit("/", 1)[-1] in ("common.sh", "start.sh", "stop.sh", "status.sh", "healthcheck.sh", "selftest.sh"):
            dst = sh_dir / n.replace("/", "_")
            dst.write_bytes(app.extractfile(m).read())
            script_paths.append((n, dst))

    crlf_inner = []
    for n, p in script_paths:
        if n.endswith(".sh") or n.endswith(".py") or n.startswith("runtime/gui/") or n.startswith("cmd/"):
            if b"\r" in p.read_bytes():
                crlf_inner.append(n)
    check("app.tgz 内脚本 LF 行尾", not crlf_inner, ", ".join(crlf_inner[:5]))

    bash = shutil.which("bash")
    if bash:
        syntax_bad = []
        targets = [(str(cmd_dir / s), f"cmd/{s}") for s in REQUIRED_CMD] + [
            (str(p), n) for n, p in script_paths if n.endswith(".sh")
        ]
        for path, label in targets:
            r = subprocess.run([bash, "-n", path], capture_output=True, text=True)
            if r.returncode != 0:
                syntax_bad.append(label + ": " + r.stderr.strip().splitlines()[-1] if r.stderr.strip() else label)
        check(f"bash -n 语法检查（{len(targets)} 个脚本）", not syntax_bad, "; ".join(syntax_bad[:3]))
    else:
        check("bash -n 语法检查", True, "skipped: bash not found")
    py = shutil.which("python") or shutil.which("python3")
    if py:
        py_bad = []
        for n, p in script_paths:
            if n.endswith(".py"):
                r = subprocess.run([py, "-m", "py_compile", str(p)], capture_output=True, text=True)
                if r.returncode != 0:
                    py_bad.append(n)
        check(f"python -m py_compile（网关/解包工具）", not py_bad, ", ".join(py_bad))
    else:
        check("python -m py_compile", True, "skipped: python not found")

    # 运行组件存在性
    for need in ("runtime/deploy.sh", "runtime/gui/start.sh", "runtime/gui/gateway.py",
                 "runtime/payload/capy-x64.tar.xz",
                 "runtime/payload/debs/all", "runtime/payload/debs/amd64"):
        hit = any(n == need or n.endswith("/" + need) or n.startswith(need + "/") or ("/" + need + "/") in n for n in app_names)
        check(f"app.tgz 含 {need}", hit)

    # 运行脚本不应依赖 dbus-run-session；应有可执行位修复与网关落地跳转
    start_sh = next((app.extractfile(n).read().decode("utf-8", "ignore") for n in app_names if n.endswith("gui/start.sh")), "")
    common_sh = next((app.extractfile(n).read().decode("utf-8", "ignore") for n in app_names if n.endswith("gui/common.sh")), "")
    gateway_py = next((app.extractfile(n).read().decode("utf-8", "ignore") for n in app_names if n.endswith("gui/gateway.py")), "")
    deploy_sh = next((app.extractfile(n).read().decode("utf-8", "ignore") for n in app_names if n.endswith("runtime/deploy.sh")), "")
    check("start.sh 不使用 dbus-run-session", "dbus-run-session" not in start_sh)
    check("common.sh 含私有 session bus 与非致命降级", "start_session_dbus" in common_sh and "dbus-daemon not found" in common_sh)
    check("启动脚本含运行时可执行位修复", "repair_runtime_perms" in common_sh and "repair_runtime_perms" in start_sh)
    check("部署脚本含 ELF 可执行位修复", "repair_exec_bits" in deploy_sh)
    check("gateway.py 含落地页跳转（landing_url）", "landing_url" in gateway_py and "send_redirect" not in gateway_py)
    check("gateway.py 支持 TCP 监听（start_server）与 /healthz", "start_server(" in gateway_py and "/healthz" in gateway_py)
    check("common.sh 默认不暴露裸端口（CAPY_GW_PORT 默认为空）", 'CAPY_GW_PORT="${CAPY_GW_PORT:-}"' in common_sh)

    status_sh = next((app.extractfile(n).read().decode("utf-8", "ignore") for n in app_names if n.endswith("gui/status.sh")), "")
    main_sh = next((outer.extractfile(m).read().decode("utf-8", "ignore")
                    for m in outer.getmembers() if m.name == "cmd/main"), "")
    # 2.0.1 修复点在包内
    check("start.sh 写盘 ports.env（端口协商唯一事实来源）", "PORTS_FILE" in start_sh and "CAPY_VNC_PORT=%s" in start_sh)
    check("start.sh gateway 启动传入 CAPY_PORTS_FILE", "CAPY_PORTS_FILE=" in start_sh)
    check("start.sh 早退判定包含 gateway（gateway_ok）", "gateway_ok" in start_sh)
    check("gateway.py 启动时读取 ports.env 兜底", "CAPY_PORTS_FILE" in gateway_py and "read_ports_file" in gateway_py)
    check("status.sh --json pid 占位符防 read 吞字段", '${pid:--}' in status_sh)
    check("status.sh --json 字符串经 jstr 转义", "jstr" in status_sh and "jstr \"$CAPY_STATE_DIR\"" in status_sh)
    check("status.sh RUNNING 计入 gateway + socket", "gateway_ok" in status_sh)
    check("main start 早退前跑 healthcheck.sh", "healthcheck.sh" in main_sh)
    check("main 不做端口猜测（pick_port 已移除）", "pick_port" not in main_sh)
    check("main 不强制对外端口（CAPY_GW_PORT 默认空）", 'CAPY_GW_PORT="${CAPY_GW_PORT:-}"' in main_sh)
    check("start.sh 守护启动 Capy（run-capy.sh）", "run-capy.sh" in start_sh and "spawn_service capy bash" in start_sh)
    check("start.sh 启动 fcitx 中文输入法", "start_ime" in start_sh and "GTK_IM_MODULE" in start_sh and "XMODIFIERS" in start_sh)
    check("x11vnc 启用 XDAMAGE 且带 -wait/-defer（无 -noxdamage）", "-noxdamage" not in start_sh and "-wait 5" in start_sh and "-defer 10" in start_sh)
    check("noVNC URL 用 resize=local 与 quality/compression", "resize=local" in start_sh and "quality=7" in start_sh and "compression=2" in start_sh)
    check("gateway.py 提供 /status 与 /restart", "/status" in gateway_py and "/restart" in gateway_py and "restart-capy.sh" in gateway_py)
    check("gateway.py 落地页为轻量 HTML 自动跳转", "location.replace" in gateway_py and "landing_html" in gateway_py)
    check("可执行位修复深度 ≤3（find -maxdepth 3）", "-maxdepth 3" in deploy_sh)
    check("common.sh 含深度可执行位修复", "-maxdepth 3" in common_sh)

    # docs/review-note.md（≤500 字审核说明）
    note_name = find_app("docs/review-note.md")
    if not note_name:
        check("app.tgz 内含 docs/review-note.md", False)
    else:
        note = app.extractfile(note_name).read().decode("utf-8", "ignore")
        note_len = len("".join(note.split()))
        check("docs/review-note.md 存在且 ≤500 字", 0 < note_len <= 500, f"{note_len} 字")
        missing_note = [k for k in REVIEW_NOTE_REQUIRED if k not in note]
        check("review-note 含全部必备要素", not missing_note, ", ".join(missing_note))

    # NOTICE.md 汉化署名
    notice_name = find_app("NOTICE.md")
    if not notice_name:
        check("app.tgz 内含 NOTICE.md", False)
    else:
        notice = app.extractfile(notice_name).read().decode("utf-8", "ignore")
        check("NOTICE.md 含汉化署名（capy-zh-patch MIT）", ZH_NOTICE in notice)

    # ELF 架构校验（两套桌面端主程序）
    expected = {"runtime/payload/capy-x64.tar.xz": EM_X86_64}
    for rel, machine in expected.items():
        name = find_app(rel)
        if not name:
            check(f"{rel} 存在", False)
            continue
        check(f"{rel} 存在", True, f"{app.getmember(name).size} B")
        try:
            with app.extractfile(name) as fh:
                with tarfile.open(fileobj=fh, mode="r|xz") as inner:
                    found = None
                    for m in inner:
                        if m.isfile() and m.name.rsplit("/", 1)[-1] == "capy":
                            found = inner.extractfile(m).read(64)
                            break
            if found is None:
                check(f"{rel} 内找到 capy 主程序", False)
            else:
                mach = elf_machine(found)
                want = "x86_64" if machine == EM_X86_64 else "aarch64"
                check(f"{rel} 内 capy 为 {want} ELF", mach == machine, f"e_machine={mach}")
        except Exception as exc:
            check(f"{rel} 可流式读取", False, str(exc)[:80])

    # x86_64 deb 目录（含 fcitx 中文输入法）
    for arch_dir, count_min in (("debs/amd64", 130), ("debs/all", 5)):
        cnt = sum(1 for n in app_names if f"payload/{arch_dir}/" in n and n.endswith(".deb"))
        check(f"payload/{arch_dir} 含 ≥{count_min} 个 deb", cnt >= count_min, str(cnt))

    # 依赖闭包实算（capy tar.xz + 全部 deb 的 ELF DT_NEEDED 差集）
    check_dependency_closure(app, app_names, tmp)

    return summarize()


def summarize() -> int:
    failed = [r for r in results if not r[0]]
    print(f"\n== 合计 {len(results)} 项：{len(results) - len(failed)} PASS / {len(failed)} FAIL ==")
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
