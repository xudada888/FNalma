# Alma for fnOS（飞牛 NAS）— 离线运行时安装包

为飞牛 fnOS 提供 Alma 应用包：官方 `alma-server` 发行版
（含 Node 运行时、Go 服务端和 Web UI）打包在 `.fpk` 内，安装后即可离线启动
使用；**智能体不在包内**，由用户在 Alma 界面里自行安装（npm 系智能体默认走
`https://registry.npmmirror.com` 国内源）。

可以构建为**单一通用包**（同时携带 x86_64 与 aarch64 两个官方 server 运行时，
启动时按 `uname -m` 选择），也可以分别构建单架构包（飞牛 App Center 依据
manifest 的 `platform` 匹配设备）：

| 目标 CPU | 产物 | manifest `platform` | 体积 |
| --- | --- | --- | --- |
| x86_64 + aarch64（通用） | `alma-<version>-all.fpk` | `all` | ~500 MB |
| x86_64 NAS | `alma-<version>-x86.fpk` | `x86` | ~252 MB |
| aarch64 NAS | `alma-<version>-arm.fpk` | `arm` | ~240 MB |

均由 `fnos/build.py --arch all|x86|arm` 构建，并使用 fnOS 开发者证书签名
（`META-INF/`）。

## 包内内容

- `app/server/x64/` 与/或 `app/server/arm64/` — 官方未修改的
  `alma-server-<version>-linux-{x64,arm64}.tar.gz` 解包
  （Node 运行时、Go 服务端、lib、Web UI/资源）。`cmd/main` 用 `uname -m`
  （x86_64 → x64，aarch64 → arm64）选择对应目录并只对其 chmod。
- `app/proxy.mjs` — 局域网反向代理：监听 `0.0.0.0:23001`（`service_port`），
  转发 HTTP/WebSocket 到 `127.0.0.1:23002`，并把 `Host`/`Origin` 重写为
  回环地址以通过 Alma 的 origin 校验（Alma 服务本身只绑定 127.0.0.1）。
- `app/ui/`（桌面入口 `alma.main`）、`app/health.mjs`、`config/privilege`
  （`run-as=package`）、`config/resource`、`cmd/main` 及 8 个生命周期脚本。
- `manifest`：中文简介，`platform=x86|arm`，`maintainer=yetone`
  （`maintainer_url=https://github.com/yetone/alma`），`distributor_url=https://alma.now`。

## 智能体与国内源

- 包内**不包含**任何智能体。打开 Alma 后，在界面的智能体/设置里按需安装即可。
- `cmd/main` 启动 Alma 时默认导出：
  - `NPM_CONFIG_REGISTRY` / `npm_config_registry` = `https://registry.npmmirror.com`
    （可用同名环境变量覆盖），因此 Alma 通过 npm/npx 安装或拉取 ACP 智能体时
    直接走国内镜像，不依赖代理。
  - `NPM_CONFIG_PREFIX` / `npm_config_prefix` = `$TRIM_PKGHOME/.npm-global`，
    `PATH` 前置 `server/runtime`、`server/resources/bun`、`app/tools/npm/bin`
    （包内自带 npm 10.9.2，官方运行时本身没有 npm/npx）、`app/bin`、
    `$TRIM_PKGHOME/.npm-global/bin`、`$TRIM_PKGHOME/.local/bin`、
    `$TRIM_PKGHOME/.bun/bin`。装进这些目录的智能体会被 Alma 自动识别为「已安装」。
- **国内源安装助手 `alma-agents`（在 PATH 上）**：覆盖 Alma 支持的全部智能体，
  全部从国内可直连源安装（npm 系走 npmmirror；`devin` 走 static.devin.ai；
  `agy` 走官方 Google Cloud Run manifest）：
  ```sh
  alma-agents list                  # 列出全部智能体、来源与安装状态
  alma-agents install all           # 一键安装全部 npm 系 + devin/agy
  alma-agents install claude codex opencode claude-code-acp gemini ...
  ```
  - 一键安装覆盖的 kind：`claude`、`codex`、`pi`、`omp`、`amp`、`opencode`、
    `grok`、`devin`、`agy`（herdr 编程智能体）；`acp-extension-claude`、
    `codex-acp`、`gemini`、`commandcode`、`dsh`、`agy-acp`、`pi-acp`（ACP 智能体）。
    安装后 Alma「编程智能体」列表会从默认 5 个扩到 10 个（含 pi/omp/devin/grok）。
  - `hermes` 需要 Python 3.14 + uv，暂不自动化（`hermesagent.com/install.sh`）。
- 注意：Alma 界面里「编程智能体」的**一键安装**现在覆盖全部 10 个 kind
  （claude/codex/pi/omp/amp/opencode/devin/hermes/agy/grok）。包内的 Go 服务端
  （`go/alma-server`）来自上游 `v0.4.3256` 的极小补丁（见
  `fnos/patches/README.md`）：配方指向本包自带的本地脚本镜像
  `http://127.0.0.1:23003/install/<kind>.sh`（`cmd/main` 启动
  `app/agent-mirror.mjs` 提供），脚本从国内可直连源安装（npm 系走 npmmirror，
  devin 走 static.devin.ai，agy 走 run.app，hermes 走 hermesagent.com）。
  不再依赖 claude.ai/chatgpt.com/opencode.ai 等被地区限制的地址。

### Alma 支持的完整智能体清单

| kind | 名称 | 安装来源（国内可用） |
| --- | --- | --- |
| claude | Claude Code | npm `@anthropic-ai/claude-code` |
| codex | Codex | npm `@openai/codex` |
| pi | pi | npm `@earendil-works/pi-coding-agent` |
| omp | omp | npm `@oh-my-pi/pi-coding-agent` |
| amp | Amp | npm `@ampcode/cli`（官方脚本 ampcode.com 也可用） |
| opencode | OpenCode | npm `opencode-ai` |
| grok | Grok Build | npm `@xai-official/grok@1.0.121` |
| devin | Devin | static.devin.ai manifest |
| agy | Antigravity | run.app manifest（官方脚本 antigravity.google 也可用） |
| hermes | Hermes | 需 Python 工具链（未自动化） |
| acp-extension-claude | Claude ACP | npm `acp-extension-claude` |
| codex-acp | Codex ACP | npm `@agentclientprotocol/codex-acp` |
| gemini | Gemini CLI | npm `@google/gemini-cli` |
| commandcode | Command Code | npm `command-code` |
| dsh | DeepSeek Harness | npm `@deepseek-ai/dsh` |
| agy-acp | Antigravity ACP | npm `agy-acp` |
| pi-acp | pi ACP | npm `pi-acp` |

## 构建

需要 Python 3.9+、`fnpack 1.3.4+`，并能访问 GitHub（或镜像）。

```sh
# 单一通用包（x86_64 + aarch64）
python3 fnos/build.py --arch all

# 单架构包
python3 fnos/build.py --arch x86
python3 fnos/build.py --arch arm

# 指定版本（默认 0.4.3256）
python3 fnos/build.py --arch all --version 0.4.3256
```

输出：`fnos/dist/alma-<version>-<x86|arm|all>.fpk`（已签名）。

环境变量：

- `ALMA_GH_MIRROR` — 下载官方 `alma-server` 的 GitHub 镜像前缀（默认
  `https://ghproxy.net/`，设空则直连 github.com）。
- `ALMA_SERVER_TARBALL_x64` / `ALMA_SERVER_TARBALL_arm64` — 使用已下载的官方发行包。
- `FNPACK_BIN` — fnpack 可执行文件路径。
- `FNOS_SIGN_KEY` / `FNOS_SIGN_CERT` — 开发者证书（默认
  `~/.capy/work/fnos-signing/developer.{key,crt}`）；缺失时回退 `--nosign`
  （仅本地调试，不能上架）。
- `FNOS_NO_SIGN=1` — 强制不签名。

首次构建会在 `fnos/.build/` 缓存 server tarball；重复构建会复用缓存。

## 校验

```sh
python3 fnos/verify.py fnos/dist/alma-0.4.3256-x86.fpk
```

校验：外层布局、manifest 字段（中文简介/官网/原作者链接）、
`checksum = md5(app.tgz)`、签名 `META-INF/` 及 `checksums.json` 全部 sha256、
9 个生命周期脚本、`config/*` JSON、图标 64/256、UI 入口与端口、
`app.tgz` 的 `server/` 结构且**不含 `agents/`**、各架构 `runtime/node` 与
`go/alma-server` 的 ELF 机器类型与 `platform` 一致（`all` 需 x86_64 与 aarch64
都在）、`cmd/main` 的 `uname -m` 选择逻辑与权限恢复（只针对 server 二进制）与
`NPM_CONFIG_REGISTRY` 导出等。

## 安装到飞牛 fnOS

1. 确认 NAS 架构：SSH 登录后执行 `uname -m`（`x86_64` 选 x86 或通用包，`aarch64` 选 arm 或通用包）。
2. fnOS 网页控制台 → **应用中心** → **手动安装**，选择对应的
   `alma-<version>-<arch>.fpk`（不确定架构时选 `alma-<version>-all.fpk`）。
3. 在应用中心启动（启用）Alma；然后在桌面打开 **Alma** 图标，或访问
   `http://<NAS 地址>:23001/`。
4. 在 Alma 界面中按需安装智能体（npm 系智能体默认走 npmmirror 国内源）。

- 默认端口 **23001**（代理监听 `0.0.0.0:23001`，Alma 内部监听 `127.0.0.1:23002`）。
- 数据位于 `$TRIM_PKGHOME`（`/vol{n}/@apphome/alma`）：
  `.local/share/alma`（对话、设置、API Key、已安装的智能体等）；pid/日志在
  `$TRIM_PKGVAR`：`alma-server.log`、`alma-proxy.log`。
- 首次启用时 `cmd/main` 会把包内 server 二进制补上可执行位（fnpack 在 Windows
  构建的包不携带 exec 位），并把服务起来；一般 10–30 秒内就绪。
- 卸载应用会删除程序文件，`@apphome/alma` 数据保留（可手动删除）。

## 安全与说明

- Alma 服务只监听回环地址；局域网只暴露 `app/proxy.mjs`。访问该端口即可控制
  服务（以包用户身份执行命令），请仅在可信局域网内使用。
- 通过带点的自定义域名访问时，需要为服务设置 `ALMA_ALLOWED_ORIGINS`
  （IP 或 `*.local` 不需要）。
- 包已用开发者证书签名（`META-INF/`）；没有证书的 `--nosign` 包仅本地调试。
- 包内是未修改的官方 `alma-server`，其自带自动更新保持默认行为，更新内容
  存放在 `$TRIM_PKGHOME` 下并在重启后生效。
