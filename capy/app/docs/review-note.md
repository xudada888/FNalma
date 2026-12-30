# Capy for fnOS 审核说明

本包为官方桌面客户端 Capy（原作者：Capy，官网 https://capy.ai ）的飞牛 fnOS 运行环境封装，仅做适配与汉化。

运行形态：完全离线，单包内置 x86_64 与 ARM64 运行时，安装启动不联网、不需 root，以专用包用户运行（run-as=package）。

图形栈：Xvfb 虚拟显示 → x11vnc（仅监听 127.0.0.1，每次启动随机 8 位密码）→ websockify/noVNC → 网关。网关对外监听 0.0.0.0:23000（manifest service_port），浏览器打开 http://<NAS>:23000/ 自动跳转到免密 noVNC；同时提供统一网关 app.sock。端口由 start.sh 写盘 ports.env 协商。

数据目录：用户数据在 $TRIM_PKGHOME/data，运行环境与日志在 $TRIM_PKGVAR。

汉化署名：界面汉化来自社区项目 wusudewu/capy-zh-patch（MIT），非官方补丁；本包为个人自用适配，不上架。

真机验证：待完成。验证步骤：安装 → 启用 → 浏览器打开 23000 端口中文界面 → 停止 → 重启 → 升级 → 卸载重装。
