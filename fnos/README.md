# Alma for fnOS（飞牛 NAS）— 完整离线安装包

为飞牛 fnOS 提供**完整离线**的 Alma 应用包：官方 `alma-server` 发行版
（含 Node 运行时、Go 服务端和 Web UI）和 Alma 官方支持的全部智能体都打包在
`.fpk` 内，安装后即可离线使用（不需要首次启动联网下载）。

由于包含架构相关的二进制，分 **x86_64** 与 **aarch64** 两个包（飞牛 App Center
依据 manifest 的 `platform` 匹配设备，装错会拒绝）：

| 目标 CPU | 产物 | manifest `platform` |
| --- | --- | --- |
| x86_64 NAS | `alma-<version>-x86.fpk` | `x86` |
| aarch64 NAS | `alma-<version>-arm.fpk` | `arm` |

两者均由 `fnos/build.py --arch x86|arm` 构建，并使用 fnOS 开发者证书签名
（`META-INF/`）。

## 包内内容

- `app/server/` — 官方未修改的 `alma-server-<version>-linux-{x64,arm64}.tar.gz` 解包
  （Node 运行时、Go 服务端、lib、Web UI/资源）。
- `app/agents/` — 智能体常用包（`node_modules` + `agents/bin` 包装），
  版本见 `fnos/agents-lock.json`，包含：
  - ACP：acp-extension-claude、codex-acp、gemini、command-code、dsh、
    agy-acp、pi-acp
  - coding：claude-code、codex、opencode、pi、omp、amp、grok，以及原生 CLI
    `agy`（Antigravity）、`devin`（Devin）。
- `app/proxy.mjs` — 局域网反向代理：监听 `0.0.0.0:23001`（`service_port`），
  转发 HTTP/WebSocket 到 `127.0.0.1:23002`，并把 `Host`/`Origin` 重写为
  回环地址以通过 Alma 的 origin 校验（Alma 服务本身只绑定 127.0.0.1）。
- `app/ui/`（桌面入口 `alma.main`）、`app/health.mjs`、`config/privilege`
  （`run-as=package`）、`config/resource`、`cmd/main` 及 8 个生命周期脚本。
- `manifest`：中文简介，`platform=x86|arm`，`maintainer=yetone`
  （`maintainer_url=https://github.com/yetone/alma`），`distributor_url=https://alma.now`。

## 构建

需要 Python 3.9+、Node 22+（含 npm）、`fnpack 1.3.4+`，并能访问 GitHub 与
npm 源。

```sh
# 一次构建一个架构
python3 fnos/build.py --arch x86
python3 fnos/build.py --arch arm

# 指定版本（默认 0.4.3193）
python3 fnos/build.py --arch x86 --version 0.4.3193
```

输出：`fnos/dist/alma-<version>-<x86|arm>.fpk`（已签名）。

环境变量：

- `NPM_REGISTRY` — 构建时安装智能体的 npm 源（默认 `https://registry.npmmirror.com`，
  可改成官方源 `https://registry.npmjs.org`）。
- `ALMA_GH_MIRROR` — 下载官方 `alma-server` 的 GitHub 镜像前缀（默认
  `https://ghproxy.net/`，设空则直连 github.com）。
- `ALMA_SERVER_TARBALL_x64` / `ALMA_SERVER_TARBALL_arm64` — 使用已下载的官方发行包。
- `FNPACK_BIN` — fnpack 可执行文件路径。
- `FNOS_SIGN_KEY` / `FNOS_SIGN_CERT` — 开发者证书（默认
  `~/.capy/work/fnos-signing/developer.{key,crt}`）；缺失时回退 `--nosign`
  （仅本地调试，不能上架）。
- `FNOS_NO_SIGN=1` — 强制不签名。

首次构建会在 `fnos/.build/` 缓存 server tarball、npm 智能体与原生 CLI；
重复构建会复用缓存。

## 校验

```sh
python3 fnos/verify.py fnos/dist/alma-0.4.3193-x86.fpk
```

校验：外层布局、manifest 字段（中文简介/官网/原作者链接）、
`checksum = md5(app.tgz)`、签名 `META-INF/` 及 `checksums.json` 全部 sha256、
9 个生命周期脚本、`config/*` JSON、图标 64/256、UI 入口与端口、
`app.tgz` 的 `server/` 与 `agents/` 结构、每个 `agents/bin/*` 包装目标存在、
`server/runtime/node` 的 ELF 架构与 `platform` 一致、`cmd/main` 的权限恢复与
启动逻辑等。

## 安装到飞牛 fnOS

1. 确认 NAS 架构：SSH 登录后执行 `uname -m`（`x86_64` 选 x86 包，`aarch64` 选 arm 包）。
2. fnOS 网页控制台 → **应用中心** → **手动安装**，选择对应的
   `alma-<version>-<arch>.fpk`。
3. 在应用中心启动（启用）Alma；然后在桌面打开 **Alma** 图标，或访问
   `http://<NAS 地址>:23001/`。

- 默认端口 **23001**（代理监听 `0.0.0.0:23001`，Alma 内部监听 `127.0.0.1:23002`）。
- 数据位于 `$TRIM_PKGHOME`（`/vol{n}/@apphome/alma`）：
  `.local/share/alma`（对话、设置、API Key 等）；pid/日志在 `$TRIM_PKGVAR`：
  `alma-server.log`、`alma-proxy.log`。
- 首次启用时 `cmd/main` 会把包内文件补上可执行位（fnpack 在 Windows 构建的包
  不会携带 exec 位），并把服务起来；一般 10–30 秒内就绪。
- 卸载应用会删除程序文件，`@apphome/alma` 数据保留（可手动删除）。

## 安全与说明

- Alma 服务只监听回环地址；局域网只暴露 `app/proxy.mjs`。访问该端口即可控制
  服务（以包用户身份执行命令），请仅在可信局域网内使用。
- 通过带点的自定义域名访问时，需要为服务设置 `ALMA_ALLOWED_ORIGINS`
  （IP 或 `*.local` 不需要）。
- 包已用开发者证书签名（`META-INF/`）；没有证书的 `--nosign` 包仅本地调试。
- 包内是未修改的官方 `alma-server`，其自带自动更新保持默认行为，更新内容
  存放在 `$TRIM_PKGHOME` 下并在重启后生效。
