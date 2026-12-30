# Capy 飞牛 fnOS 安装包（capy 0.14.1，x86_64）

把 Capy（https://capy.ai ，Capy / Scrapybara）官方 Linux 桌面端 0.14.1 封装成飞牛 fnOS 的 `.fpk`：x86_64 单架构（`platform=x86`），离线运行，不需要 root。安装 → 启用 → **在飞牛桌面点 Capy 图标**，直接在内嵌窗口里看到 Capy 简体中文界面（走 fnOS 统一网关 `app.sock`，不暴露裸端口、不用记网址）。

## 产品形态

- 专用包用户（`config/privilege: run-as=package`）启动 `Xvfb（1440x900x24@96dpi）→ x11vnc（仅 127.0.0.1、每次启动随机 8 位密码，启用 XDAMAGE，-wait 5 -defer 10）→ websockify/noVNC（127.0.0.1）→ gateway（fnOS 统一网关 app.sock，前缀 /app/capy）→ fcitx 中文输入法 → Capy 官方 Electron 0.14.1 桌面端（已内置简体中文汉化层）`。
- 桌面入口（`ui/config`）：`capy.main`，`type=iframe`，`gatewayPrefix=/app/capy`，`gatewaySocket=app.sock`，`url=/app/capy`；manifest `checkport=false`、不声明 `service_port`。
- 网关根路径返回轻量落地页并自动进入 noVNC（`resize=local&quality=7&compression=2&autoconnect=1`），密码由本次启动随机生成、自动带上。
- 网关控制端点（同前缀）：`/app/capy/status`（JSON，含 capy 是否在跑）、`/app/capy/restart`（重新启动 Capy 客户端）、`/app/capy/healthz`。
- **关闭窗口不会黑屏**：`run-capy.sh` 守护循环会在 Capy 退出后 1–5 秒内自动重新拉起；黑屏时也可访问 `/restart` 或重进图标。
- **中文输入**：包内 sysroot 自带 fcitx + fcitx-pinyin（拼音）+ fcitx GTK3 前端；进入桌面后用 `Ctrl+Space` 切换中英文。

## 装后 5 分钟自查清单

1. **能否打开**：飞牛桌面点 Capy 图标 → 1–3 秒内出现虚拟桌面与 Capy 窗口；首次启用需先离线解包约 400 MB（约 1 分钟），期间界面显示「启用中」属正常。
2. **登录**：在 Capy 窗口里用邮箱验证码 / TOTP 登录（虚拟桌面里没有外部浏览器，勿选需要外部浏览器的 OAuth/passkey）。登录成功后进入主界面。
3. **中文输入**：点任意输入框 → 按 `Ctrl+Space` → 输入 `nihao` 应出现中文候选词；再按 `Ctrl+Space` 切回英文。
4. **清晰度/流畅度**：窗口随 fnOS 内嵌框自适应缩放，文字应清晰无明显拉伸；鼠标移动与点击无 1 秒以上延迟。
5. **关闭恢复**：点 Capy 窗口的关闭按钮 → 约 2–5 秒后应自动回到登录/主界面；或点落地页「重新启动 Capy」，或重进桌面图标。
6. **停止/重开**：应用中心「停止」再「启用」，应能再次进入且无需重登。
7. **日常更顺滑的用法**：浏览器直接打开 https://capy.ai 登录同一账号（原生网页端，最流畅）；NAS 上的 Capy 客户端作为已配对设备继续接活，虚拟桌面只在首次配对时使用。

### 失败时 SSH 自查（NAS 上执行）

```sh
# 1) 运行状态（pid/端口/网关 socket）；期望 running: true 或能看出哪一项 DOWN
sudo -u capy bash /var/apps/capy/target/runtime/gui/status.sh
#    或用 status.sh --json 看机器可读输出

# 2) 端口与进程；期望：5999/6080 仅 127.0.0.1 监听，app.sock 存在，Xvfb/x11vnc/websockify/fcitx/capy 都在
ss -tlnp | grep -E '5999|6080'
ls -l /var/apps/capy/target/app.sock
ps -ef | grep -E 'Xvfb|x11vnc|websockify|gateway.py|fcitx|/capy/capy'

# 3) 健康检查（走 app.sock）；期望 HEALTHY
sudo -u capy bash /var/apps/capy/target/runtime/gui/healthcheck.sh

# 4) 日志；先看 install.log，再看 capy.log 是否报错（缺库 / DISPLAY / sandbox）
tail -n 50 /vol1/@appdata/capy/logs/install.log
tail -n 80 /vol1/@appdata/capy/gui/logs/capy.log
tail -n 30 /vol1/@appdata/capy/gui/logs/start.log 2>/dev/null
tail -n 30 /vol1/@appdata/capy/gui/logs/gateway.log
tail -n 30 /vol1/@appdata/capy/gui/logs/x11vnc.log
cat /vol1/@appdata/capy/gui/ports.env
```

常见原因：`capy.log` 里 `Missing library` → 依赖缺失；`Cannot open display` → Xvfb 没起来；`GET /restart` 返回 500 → 检查 `$TRIM_PKGVAR/gui/logs/capy.log`。

## 目录结构（工程源码）

```
Capy/
├── manifest.tmpl                  # @VERSION@ @PLATFORM@ @CHANGELOG@ 占位符
├── cmd/                           # 9 个生命周期脚本（全部 LF、0755）
│   ├── main                       # start | stop | status
│   ├── install_init / install_callback
│   ├── upgrade_init / upgrade_callback
│   ├── uninstall_init / uninstall_callback
│   └── config_init / config_callback
├── config/privilege, config/resource
├── wizard/uninstall
├── ICON.PNG (64×64) / ICON_256.PNG (256×256)   # 官方 mascot 图标
├── app/
│   ├── NOTICE.md / docs/review-note.md
│   ├── ui/config, ui/images/icon_{64,256}.png
│   └── runtime/
│       ├── deploy.sh / deb_extract.py / tar_xz_extract.py
│       ├── gui/{common.sh,start.sh,stop.sh,status.sh,healthcheck.sh,selftest.sh,gateway.py,run-capy.sh,restart-capy.sh}
│       └── payload/{capy-x64.tar.xz, debs/{all,amd64}/, licenses/}
├── build.py / verify.py / README.md
```

## 路径约定

| 用途 | 位置 |
| --- | --- |
| 应用文件 | `$TRIM_APPDEST`（`app.sock` 创建在此） |
| 运行环境、pid、日志 | `$TRIM_PKGVAR`（`runtime/`、`gui/{pids,logs,run}`、`logs/install.log`） |
| 用户数据（Capy 配置与登录状态） | `$TRIM_PKGHOME/data`（卸载默认保留） |
| 首次部署日志 | `/tmp/capy-install.log` |
| 运行期日志 | `$TRIM_PKGVAR/gui/logs/`：`capy.log`、`xvfb.log`、`x11vnc.log`、`websockify.log`、`gateway.log`、`fcitx.log`、`dbus.log` |
| 端口协商 | `$TRIM_PKGVAR/gui/ports.env`（`CAPY_VNC_PORT` / `CAPY_WEB_PORT`） |

## 构建

前置：fnpack 1.3.4（`tools/bin/fnpack.exe`）、Python 3.8+、开发者证书（`FNOS_SIGN_KEY` / `FNOS_SIGN_CERT` 或已导入）。

```bash
python3 build.py --version 0.14.1 --arch x86            # dist/capy-0.14.1.fpk（签名）
python3 verify.py dist/capy-0.14.1.fpk                  # 全项断言，全过才交付
```

## 安全与权限

- 全程以包用户运行（`run-as=package`），脚本拒绝以 root 运行。
- x11vnc/websockify 仅绑 127.0.0.1；对外只有 fnOS 统一网关 socket（由 fnOS 校验登录态）。
- 运行环境装在 `$TRIM_PKGVAR/runtime`，不修改系统目录；卸载默认保留 `$TRIM_PKGHOME` 用户数据。

## 汉化与许可

- 桌面端本体为 Scrapybara 官方 `capy 0.14.1` Linux 版；**界面汉化运行时与词典来自社区项目 wusudewu/capy-zh-patch（MIT），仅做适配，非官方补丁**（见 `app/NOTICE.md`）。
- 本包为个人自用第三方适配，闭源软件不上架、不含任何凭证；官方：https://capy.ai ，下载：https://capy.ai/download 。

## payload 说明（不入库）

`app/runtime/payload/` 体积约 175 MB（其中 `capy-x64.tar.xz` 约 122 MB，超过 GitHub 单文件 100 MB 限制），
因此不打进仓库，构建前需自行准备：

- `payload/capy-x64.tar.xz`：官方 Capy Linux x86_64 桌面端 0.14.1（解压到运行目录 `capy/`）
- `payload/debs/all/` 与 `payload/debs/amd64/`：Debian 12 (bookworm) 运行依赖（Xvfb、x11vnc、websockify/noVNC、fcitx + 拼音、中文字体等）
- `payload/licenses/LICENSES.chromium.html.xz`：Chromium/Electron 许可文件

其余均为源码（`build.py` / `verify.py` / `cmd/` / `app/runtime/gui/` / `manifest.tmpl` 等）。
