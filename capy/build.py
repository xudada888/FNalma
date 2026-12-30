#!/usr/bin/env python3
"""Capy 飞牛 fnOS .fpk 构建脚本（按 fnos-fpk 技能流程）。

步骤：
  1. 组装 stage：cmd/ 9 个生命周期脚本、config/、wizard/、ICON*.PNG、app/（含双架构运行时）与渲染后的 manifest；
  2. 统一 LF 行尾；
  3. 调用 fnpack build 生成 app.tgz 并签名（生成 META-INF/）；
  4. 把外层 tar 的模式位规范化为 Unix 语义（cmd/* 0755、目录 0755、其余 0644）——只改 headers，不改内容与签名；
  5. 输出 dist/capy-<version>.fpk，并打印大小与 sha256。

用法：python3 build.py [--version 0.14.1] [--arch all|x86|arm] [--nosign]
"""

import argparse
import gzip
import hashlib
import io
import os
import shutil
import stat
import subprocess
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent

CHANGELOG = (
    "0.14.1（飞牛适配 v2）：x86_64 单架构；桌面图标走 fnOS 统一网关内嵌打开（不再暴露 23000 裸端口）；"
    "新增 fcitx 中文拼音输入（Ctrl+Space 切换）；Xvfb 1440x900 + noVNC resize=local 清晰自适应；"
    "x11vnc 启用 XDAMAGE/-wait/-defer 更流畅；Capy 客户端守护自动重启（关窗口不再黑屏）与 /restart 一键恢复；"
    "入口轻量落地页，官方 mascot 图标。"
)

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


def find_fnpack() -> str:
    env = os.environ.get("FNPACK")
    if env and Path(env).exists():
        return env
    for cand in (
        ROOT / "tools" / "bin" / "fnpack.exe",
        ROOT / "tools" / "bin" / "fnpack",
        Path(shutil.which("fnpack") or "/nonexistent"),
    ):
        if cand.exists():
            return str(cand)
    sys.exit("ERROR: 找不到 fnpack（可用 FNPACK 环境变量指定，或放到 tools/bin/fnpack[.exe]）")


def copy_file(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)


def copy_tree(src: Path, dst: Path) -> None:
    for dirpath, dirnames, filenames in os.walk(src):
        dirnames[:] = [d for d in dirnames if d != "__pycache__"]
        rel = Path(dirpath).relative_to(src)
        (dst / rel).mkdir(parents=True, exist_ok=True)
        for name in filenames:
            if name.endswith((".pyc", ".pyo")) or name == ".DS_Store":
                continue
            copy_file(Path(dirpath) / name, dst / rel / name)


def normalize_lf(path: Path) -> None:
    data = path.read_bytes()
    if b"\r\n" in data:
        path.write_bytes(data.replace(b"\r\n", b"\n"))


def render_manifest(version: str, platform: str) -> str:
    tmpl = (ROOT / "manifest.tmpl").read_text(encoding="utf-8")
    return (
        tmpl.replace("@VERSION@", version)
        .replace("@PLATFORM@", platform)
        .replace("@CHANGELOG@", CHANGELOG)
    )


def assemble(stage: Path, version: str, platform: str) -> None:
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True)

    missing = [s for s in REQUIRED_CMD if not (ROOT / "cmd" / s).is_file()]
    if missing:
        sys.exit("ERROR: 缺少生命周期脚本: " + ", ".join(missing))

    for name in ("ICON.PNG", "ICON_256.PNG"):
        copy_file(ROOT / name, stage / name)
    for d in ("cmd", "config", "wizard"):
        if (ROOT / d).exists():
            copy_tree(ROOT / d, stage / d)
    copy_tree(ROOT / "app", stage / "app")

    for d in ("cmd", "app/runtime/gui", "app/runtime"):
        base = stage / d
        if base.is_dir():
            for f in base.iterdir():
                if f.is_file() and (f.suffix in (".sh", ".py") or d == "cmd"):
                    normalize_lf(f)

    (stage / "manifest").write_text(render_manifest(version, platform), encoding="utf-8", newline="\n")


def desired_mode(name: str, isdir: bool) -> int:
    if isdir:
        return 0o755
    if name.startswith("cmd/"):
        return 0o755
    return 0o644


def normalize_fpk_modes(src_fpk: Path, dst_fpk: Path) -> None:
    with tarfile.open(src_fpk, "r:gz") as src:
        members = []
        for m in src.getmembers():
            data = b""
            if m.isfile():
                fh = src.extractfile(m)
                data = fh.read() if fh else b""
            members.append((m, data))

    dst_fpk.parent.mkdir(parents=True, exist_ok=True)
    with open(dst_fpk, "wb") as raw:
        with gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as gz:
            with tarfile.open(fileobj=gz, mode="w") as dst:
                for m, data in members:
                    ti = tarfile.TarInfo(name=m.name)
                    ti.type = m.type
                    ti.size = len(data) if m.isfile() else 0
                    ti.mtime = int(m.mtime or 0)
                    ti.mode = desired_mode(m.name, m.isdir())
                    ti.uid = 0
                    ti.gid = 0
                    ti.uname = "root"
                    ti.gname = "root"
                    if m.issym():
                        ti.linkname = m.linkname
                    if m.isfile():
                        dst.addfile(ti, io.BytesIO(data))
                    else:
                        dst.addfile(ti)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser(description="Build Capy fnOS fpk")
    ap.add_argument("--version", default="0.14.1")
    ap.add_argument("--arch", default="x86", choices=["x86"])
    ap.add_argument("--nosign", action="store_true", help="调试用：不签名（只能本地手动安装）")
    ap.add_argument("--keep-stage", action="store_true", help="保留 build/stage 便于排查")
    args = ap.parse_args()

    platform = "x86"
    fnpack = find_fnpack()
    stage = ROOT / "build" / "stage"
    out_dir = ROOT / "dist"

    print(f"[1/4] 组装 stage（version={args.version} platform={platform}）…")
    assemble(stage, args.version, platform)

    print("[2/4] fnpack build" + (" --nosign" if args.nosign else "（签名）") + " …")
    cmd = [fnpack, "build", "-d", str(stage)]
    if args.nosign:
        cmd.append("--nosign")
    else:
        key = os.environ.get("FNOS_SIGN_KEY", "")
        cert = os.environ.get("FNOS_SIGN_CERT", "")
        if key and cert:
            cmd += ["--key", key, "--cert", cert]
    res = subprocess.run(cmd, cwd=str(stage), capture_output=True, text=True)
    tail = "\n".join((res.stdout + res.stderr).strip().splitlines()[-6:])
    if res.returncode != 0:
        sys.stderr.write(tail + "\n")
        sys.exit("ERROR: fnpack build 失败")

    produced = sorted(stage.glob("*.fpk"))
    if not produced:
        sys.exit("ERROR: fnpack 没有生成 .fpk")
    src_fpk = produced[0]

    print("[3/4] 规范化外层权限位并输出到 dist/ …")
    suffix = "-nosign" if args.nosign else ""
    dst_fpk = out_dir / f"capy-{args.version}{suffix}.fpk"
    normalize_fpk_modes(src_fpk, dst_fpk)

    if not args.keep_stage:
        shutil.rmtree(stage, ignore_errors=True)

    size = dst_fpk.stat().st_size
    print("[4/4] 完成")
    print(f"FPK   : {dst_fpk}")
    print(f"SIZE  : {size} bytes ({size / 1024 / 1024:.1f} MB)")
    print(f"SHA256: {sha256_file(dst_fpk)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
