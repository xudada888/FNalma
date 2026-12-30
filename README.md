# FNalma — 飞牛版 Alma

把 [Alma](https://alma.now)（本地优先的 AI Agent 应用 / herdr 图形客户端）打包成
飞牛 fnOS（NAS）可直接安装的 `.fpk` 应用包，并针对中国大陆网络做了智能体国内源安装适配。

- **开发者（原作者）**：yetone — [yetone/alma](https://github.com/yetone/alma)
- **发布者**：许大大
- **官网**：[alma.now](https://alma.now)
- **运行时版本**：官方 `alma-server` `0.4.3193`（未修改官方前端与服务端主体，Node 运行时、Go 服务端、Web UI 全部来自官方发行包）
- **平台**：飞牛 fnOS，`platform=all` 通用包可同时携带 x86_64 与 aarch64 两套运行时，启动时按 `uname -m` 自动识别；也可分别构建 `x86` / `arm` 单架构包

> `capy/`：Capy 桌面端（x86_64）的飞牛 fnOS 封装工程，见 [capy/README.md](capy/README.md)。

> 本仓库只包含 fpk 的打包源码（Python 构建/校验脚本、生命周期脚本、反代、智能体国内源安装脚本与 Go 服务端补丁说明）。
> 不包含任何证书私钥、访问令牌或已构建的大体积 `.fpk` 产物。

## 目录结构

```
fnos/
  build.py              # 下载官方运行时 → 组装 stage → fnpack 构建 + 开发者证书签名
  verify.py             # 产物校验：布局、manifest、checksum、签名、架构、端口、国内源配置等
  manifest.tmpl         # fpk manifest 模板（desc 中文简介、maintainer=yetone、distributor=许大大）
  agents-lock.json      # 智能体 npm 包版本锁定（国内源一键安装用）
  ICON.PNG / ICON_256.PNG
  cmd/                  # 8 个生命周期脚本 + cmd/main 启动入口
  config/               # privilege（run-as=package）、resource
  app/
    proxy.mjs           # 局域网反向代理（0.0.0.0:23001 → 127.0.0.1:23002，重写 Host/Origin）
    health.mjs          # 健康检查
    agent-mirror.mjs    # 本地安装脚本镜像服务（127.0.0.1:23003/install/<kind>.sh）
    agent-scripts/      # 10 个编程智能体的国内源安装脚本
    bin/alma-agents     # 命令行安装助手：alma-agents list / install ...
    tools/npm/          # 随包 npm（官方运行时不含 npm/npx，ACP 智能体安装需要）
    ui/                 # 桌面入口与图标
  patches/              # Go 服务端「智能体配方指向本地镜像」的最小补丁与说明
  README.md             # 包内详细说明（构建、校验、安装、数据目录等）
```

## 特性

- **单包通用**：`--arch all` 产出的 `alma-<version>-all.fpk` 同时包含 x86_64 与 aarch64 官方运行时，`cmd/main` 启动时根据 `uname -m` 选择 `server/x64` 或 `server/arm64`，只对对应架构二进制补可执行位。
- **离线运行时**：官方 `alma-server` 发行版完整打包在 `.fpk` 内（Node、Go 服务端、Web UI），安装后无需联网即可启动 Alma。
- **官方端口与入口**：Alma 服务仅监听 `127.0.0.1:23002`，局域网通过 `app/proxy.mjs` 暴露 **23001** 端口；同时在 fnOS 桌面生成 Alma 图标。
- **国内源智能体一键安装**：见下一节。
- **官方运行时保持默认**：服务端 API、Web UI 与版本号均与官方一致，仅对「编程智能体」的安装配方做了最小补丁（见 `fnos/patches/README.md`）。

## 智能体一键安装（国内源 + 本地镜像补丁）

Alma 官方的一键安装脚本来自 `claude.ai`、`chatgpt.com`、`opencode.ai` 等地址，在中国大陆/香港会被地区限制或连接重置。本包做了两层适配：

1. **npm 国内源**：`cmd/main` 启动时导出 `NPM_CONFIG_REGISTRY=https://registry.npmmirror.com`（可用同名环境变量覆盖），Alma 通过 npm/npx 安装 ACP 智能体时直接走国内镜像。
2. **本地镜像补丁**：`patches/agent-recipes-mirror.patch` 对上游 `v0.4.3193` 的 `server-go/internal/herdr` 做了最小改动：
   - `AgentRecipes` 覆盖全部 10 个编程智能体（claude、codex、pi、omp、amp、opencode、devin、hermes、agy、grok），`SHURL` 全部指向 `http://127.0.0.1:23003/install/<kind>.sh`；
   - 列表不再只显示「已安装或可安装」的 5 个，10 个智能体全部可见；
   - 安装脚本由包内 `app/agent-mirror.mjs` 提供，实际从国内可直连源安装：npm 系走 `registry.npmmirror.com`，`devin` 走 `static.devin.ai`，`agy` 走官方 Google Cloud Run manifest，`hermes` 走 `hermesagent.com`（需 Python/uv，未自动化）。

因此，在 Alma 界面的「编程智能体」页面点一键安装，或 SSH 执行命令行助手，都可以直接从国内源完成安装：

```sh
alma-agents list                 # 列出全部智能体、来源与安装状态
alma-agents install all          # 一键安装全部 npm 系 + devin / agy
alma-agents install claude codex opencode ...
```

安装位置：`$TRIM_PKGHOME/.npm-global/bin` 与 `$TRIM_PKGHOME/.local/bin`（均在 Alma 的 PATH 探测范围内，装完即可被识别为「已安装」）。

## 构建

依赖：Python 3.9+、[fnpack](https://github.com/FNOSPILOT-Keynes/fnpack) 1.3.4+，可访问 GitHub（或镜像）。

```sh
# 通用包（x86_64 + aarch64，platform=all，自动识别架构）
python3 fnos/build.py --arch all

# 单架构包
python3 fnos/build.py --arch x86
python3 fnos/build.py --arch arm

# 指定官方运行时版本（默认 0.4.3193）
python3 fnos/build.py --arch all --version 0.4.3193
```

产物输出到 `fnos/dist/alma-<version>-<x86|arm|all>.fpk`。

常用环境变量：

| 变量 | 说明 |
| --- | --- |
| `ALMA_GH_MIRROR` | 下载官方 `alma-server` 的 GitHub 镜像前缀，默认 `https://ghproxy.net/`；设为空则直连 github.com |
| `ALMA_SERVER_TARBALL_x64` / `ALMA_SERVER_TARBALL_arm64` | 使用已下载的官方发行包 |
| `FNPACK_BIN` | `fnpack` 可执行文件路径（默认 `fnos/.build/fnpack` 或在 PATH 查找） |
| `FNOS_SIGN_KEY` / `FNOS_SIGN_CERT` | 开发者证书私钥与证书路径（默认 `~/.capy/work/fnos-signing/developer.{key,crt}`） |
| `FNOS_NO_SIGN=1` | 强制不签名（仅本地调试，无法通过 fnOS 应用中心上架/安装） |

首次构建会把官方 server tarball 缓存到 `fnos/.build/`，重复构建直接复用；`.build/`、`dist/`、`__pycache__/` 均为本地构建产物，已排除在仓库之外。

## 签名

- 使用 fnOS 开发者证书（`developer.key` + `developer.crt`）由 `fnpack` 对 `.fpk` 签名，产物内含 `META-INF/` 与 `checksums.json`。
- 证书由使用者自行准备，通过 `FNOS_SIGN_KEY` / `FNOS_SIGN_CERT` 指向，或放到默认目录 `~/.capy/work/fnos-signing/`。
- **本仓库不包含任何证书、私钥或 token**；找不到证书时 `build.py` 会回退 `--nosign`（仅本地调试，不能上架 fnOS）。

## 校验

```sh
python3 fnos/verify.py fnos/dist/alma-0.4.3193-all.fpk
```

`verify.py` 会检查：外层布局、manifest 字段（中文简介、官网、原作者链接、`platform`）、`checksum = md5(app.tgz)`、`META-INF/` 签名与 `checksums.json` 内全部 sha256、9 个生命周期脚本、`config/*` JSON、图标 64/256、UI 入口与端口、`app.tgz` 结构且不含旧的 `bootstrap.sh`、各架构 `runtime/node` 与 `go/alma-server` 的 ELF 机器类型与 `platform` 一致（`all` 必须同时含 x86_64 与 aarch64）、`cmd/main` 的 `uname -m` 选择逻辑与 `NPM_CONFIG_REGISTRY`/内置 npm/`alma-agents` 配置、Go 服务端补丁标记等。

## 安装到飞牛 fnOS

1. 确认 NAS 架构：SSH 登录后执行 `uname -m`（`x86_64` 选 x86 包或通用包，`aarch64` 选 arm 包或通用包）。
2. 打开 fnOS 网页控制台 → **应用中心** → **手动安装**，选择 `alma-<version>-<x86|arm|all>.fpk`。
3. 在应用中心启用 Alma（首次启用会将包内二进制补上可执行位并启动服务，通常 10–30 秒就绪）。
4. 从桌面打开 **Alma** 图标，或浏览器访问 `http://<NAS 地址>:23001/`。
5. 在 Alma 界面「编程智能体」页面一键安装智能体（走国内源），或 SSH 执行 `alma-agents install all`。

说明：

- 默认端口 **23001**（反代监听 `0.0.0.0:23001`），Alma 本体监听 `127.0.0.1:23002`，本地安装脚本镜像监听 `127.0.0.1:23003`。
- 数据位于 `$TRIM_PKGHOME`（`/vol{n}/@apphome/alma`）：`.local/share/alma`（对话、设置、API Key、已安装的智能体）；日志在 `$TRIM_PKGVAR`。
- 卸载应用会删除程序文件，`@apphome/alma` 下的数据保留。
- 访问 23001 端口即可控制 Alma 服务（以包用户身份执行命令），请仅在可信局域网内使用。

## 相关链接

- 上游项目：[yetone/alma](https://github.com/yetone/alma)
- 官方发行包：[yetone/alma-releases](https://github.com/yetone/alma-releases)
- 官网：[alma.now](https://alma.now)
- 包内详细说明：[fnos/README.md](fnos/README.md)
- Go 服务端补丁说明：[fnos/patches/README.md](fnos/patches/README.md)
