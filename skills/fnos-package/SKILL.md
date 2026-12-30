---
name: fnos-package
description: Build, verify, or explain the Alma offline .fpk package for fnOS (飞牛 NAS) from the FNalma repository. Use when asked to build, sign, check, or install the Alma package on a fnOS NAS.
---

# FNalma — 飞牛 fnOS 打包

The FNalma repository holds the fnOS packaging sources under `fnos/`:
build script `fnos/build.py`, manifest template `fnos/manifest.tmpl`,
package lifecycle scripts under `fnos/cmd/`, the LAN reverse proxy
`fnos/app/proxy.mjs`, and the verifier `fnos/verify.py`.
Read `fnos/README.md` for the full description.

## Build

```sh
python3 fnos/build.py --arch x86    # x86_64 NAS -> fnos/dist/alma-<version>-x86.fpk
python3 fnos/build.py --arch arm    # aarch64 NAS -> fnos/dist/alma-<version>-arm.fpk
```

Needs Python 3.9+, Node 22+ (with npm), fnpack 1.3.4+, and network access to
GitHub and npm. Useful environment variables: `NPM_REGISTRY`,
`ALMA_GH_MIRROR`, `ALMA_SERVER_TARBALL_x64` / `ALMA_SERVER_TARBALL_arm64`,
`FNPACK_BIN`, `FNOS_SIGN_KEY` / `FNOS_SIGN_CERT`, `FNOS_NO_SIGN=1`.

## Verify

```sh
python3 fnos/verify.py fnos/dist/alma-<version>-x86.fpk
```

## Install on fnOS

1. On the NAS run `uname -m`: `x86_64` -> x86 package, `aarch64` -> arm package.
2. fnOS Web console -> 应用中心 -> 手动安装 -> pick the `.fpk`.
3. Start Alma, then open the Alma desktop icon or http://<NAS IP>:23001/.
