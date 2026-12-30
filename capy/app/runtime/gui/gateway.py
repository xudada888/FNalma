#!/usr/bin/env python3
"""HTTP + WebSocket reverse proxy for the Capy headless GUI stack.

Two listeners, both forwarding to the loopback websockify/noVNC server:
  * TCP   CAPY_GW_BIND:CAPY_GW_PORT (0.0.0.0:23000, manifest service_port):
          LAN access at http://<NAS>:23000/ ; "/" redirects to the noVNC page
          carrying this start's random VNC password;
  * Unix  CAPY_GW_SOCK (${TRIM_APPDEST}/app.sock, fnOS unified gateway):
          strips CAPY_GW_PREFIX (/app/capy) from the request path.
Standard library only (Python 3.8+).
"""

import asyncio
import html
import json
import os
import signal
import subprocess
import sys

PORTS_FILE = os.environ.get("CAPY_PORTS_FILE", "")


def read_ports_file(path: str) -> dict:
    """启动链路写盘的端口协商文件（CAPY_VNC_PORT / CAPY_WEB_PORT / CAPY_GW_PORT）。"""
    out = {}
    if not path:
        return out
    try:
        with open(path, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                out[key.strip()] = value.strip()
    except OSError:
        pass
    return out


_ports = read_ports_file(PORTS_FILE)
BACKEND_HOST = os.environ.get("CAPY_GW_BACKEND_HOST", "127.0.0.1")
BACKEND_PORT = int(os.environ.get("CAPY_GW_BACKEND_PORT") or _ports.get("CAPY_WEB_PORT") or "6080")
SOCK_PATH = os.environ.get("CAPY_GW_SOCK", "")
if len(sys.argv) > 1 and sys.argv[1] and not sys.argv[1].startswith("-"):
    SOCK_PATH = sys.argv[1]
if SOCK_PATH == "/dev/null":
    SOCK_PATH = ""
PREFIX = os.environ.get("CAPY_GW_PREFIX", "/app/capy").rstrip("/")
URL_FILE = os.environ.get("CAPY_GW_URL_FILE", "")
GUI_DIR = os.environ.get("CAPY_GUI_DIR", os.path.dirname(os.path.abspath(__file__)))
STATE_DIR = os.environ.get("CAPY_STATE_DIR", "")
TCP_BIND = os.environ.get("CAPY_GW_BIND", "")
TCP_PORT = int(os.environ.get("CAPY_GW_PORT") or _ports.get("CAPY_GW_PORT") or "0")

HEADER_LIMIT = 64 * 1024


def landing_url(prefix: str) -> str:
    """Path (with query) that boots noVNC with the current session password."""
    default = (prefix or "") + "/vnc.html?autoconnect=1&resize=scale&reconnect=true"
    if URL_FILE:
        try:
            with open(URL_FILE, "r", encoding="utf-8") as fh:
                value = fh.read().strip()
            if value.startswith("/"):
                return value if not prefix or value.startswith(prefix) else prefix + value
        except OSError:
            pass
    return default


def capy_pid():
    if not STATE_DIR:
        return None
    try:
        with open(os.path.join(STATE_DIR, "pids", "capy.pid"), "r", encoding="utf-8") as fh:
            pid = int(fh.read().strip())
    except (OSError, ValueError):
        return None
    try:
        os.kill(pid, 0)
    except OSError:
        return None
    return pid


async def send_response(writer: asyncio.StreamWriter, status: str, ctype: str, body: bytes) -> None:
    writer.write(
        ("HTTP/1.1 " + status + "\r\n").encode("latin-1")
        + b"Cache-Control: no-store\r\n"
        + b"Content-Type: " + ctype.encode("latin-1") + b"; charset=utf-8\r\n"
        + b"Content-Length: " + str(len(body)).encode() + b"\r\n"
        + b"Connection: close\r\n\r\n"
        + body
    )
    try:
        await writer.drain()
    except Exception:
        pass
    try:
        writer.close()
    except Exception:
        pass


def landing_html(prefix: str) -> bytes:
    """Lightweight landing page: jumps straight into noVNC, with status + restart."""
    target = landing_url(prefix)
    t = html.escape(target, quote=True)
    base = html.escape(prefix or "", quote=True)
    page = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Capy</title>
<style>
html,body{margin:0;height:100%;background:#101114;color:#e6e6e6;font:15px/1.6 system-ui,-apple-system,"Microsoft YaHei",sans-serif}
.wrap{height:100%;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:10px;text-align:center}
a,button{color:#7cc4ff;background:none;border:1px solid #2c3240;border-radius:8px;padding:6px 14px;font-size:14px;cursor:pointer;text-decoration:none}
.small{color:#8b93a1;font-size:13px}
</style></head><body>
<div class="wrap">
<div>正在进入 Capy…</div>
<div class="small" id="st">虚拟桌面正在连接，若无反应请稍候或点击下方按钮。</div>
<div><a href="__TARGET__">进入 Capy 桌面</a> <button onclick="fetch('__BASE__/restart',{method:'POST'}).then(r=>r.text()).then(t=>document.getElementById('st').textContent=t)">重新启动 Capy</button></div>
</div>
<script>setTimeout(function(){location.replace("__TARGET__");}, 150);</script>
</body></html>
"""
    return page.replace("__TARGET__", t).replace("__BASE__", base).encode("utf-8")


def do_restart():
    script = os.path.join(GUI_DIR, "restart-capy.sh")
    if not os.path.isfile(script):
        return False, "restart-capy.sh not found"
    try:
        subprocess.Popen(["/bin/bash", script], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
        return True, "Capy 正在重新启动，请稍候几秒"
    except Exception as exc:
        return False, "restart failed: %s" % exc


def strip_prefix(path: str, prefix: str) -> str:
    if not prefix:
        return path
    if path == prefix:
        return "/"
    if path.startswith(prefix + "/"):
        rest = path[len(prefix):]
        return rest if rest else "/"
    if path.startswith(prefix + "?"):
        return "/" + path[len(prefix):]
    return path


def local_path(target: str) -> str:
    return target.split("?", 1)[0].split("#", 1)[0]


def rewrite_head(raw: bytes, upgrade: bool, prefix: str) -> bytes:
    text = raw.decode("latin-1")
    lines = text.split("\r\n")
    request_line = lines[0].split(" ")
    if len(request_line) >= 3:
        method, path, version = request_line[0], request_line[1], request_line[2]
        path = strip_prefix(path, prefix)
        lines[0] = " ".join([method, path, version])
    out = [lines[0]]
    for line in lines[1:]:
        if not line:
            continue
        low = line.lower()
        if low.startswith("host:"):
            out.append("Host: %s:%d" % (BACKEND_HOST, BACKEND_PORT))
            continue
        out.append(line)
    if prefix:
        out.append("X-Forwarded-Prefix: " + prefix)
    if not upgrade:
        out.append("Host: %s:%d" % (BACKEND_HOST, BACKEND_PORT))
        out.append("Connection: close")
    return ("\r\n".join(out) + "\r\n\r\n").encode("latin-1")


async def pump(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while True:
            data = await reader.read(65536)
            if not data:
                break
            writer.write(data)
            await writer.drain()
    except Exception:
        pass
    finally:
        try:
            writer.close()
        except Exception:
            pass


def make_handler(prefix: str):
    async def handle(client_reader: asyncio.StreamReader, client_writer: asyncio.StreamWriter) -> None:
        try:
            head = await asyncio.wait_for(client_reader.readuntil(b"\r\n\r\n"), timeout=30)
        except Exception:
            client_writer.close()
            return
        head_text = head.decode("latin-1").lower()
        upgrade = ("upgrade: websocket" in head_text) or ("connection: upgrade" in head_text)

        if not upgrade:
            request_line = head.split(b"\r\n", 1)[0].decode("latin-1")
            parts = request_line.split(" ")
            method = parts[0] if parts else "GET"
            target = parts[1] if len(parts) >= 3 else "/"
            path_only = local_path(target)
            local = strip_prefix(path_only, prefix)
            roots = ("", "/")
            if prefix:
                roots = roots + (prefix, prefix + "/")
            if path_only in roots:
                if "text/html" in head_text:
                    await send_response(client_writer, "200 OK", "text/html", landing_html(prefix))
                else:
                    await send_response(client_writer, "200 OK", "text/html", landing_html(prefix))
                return
            if local == "/healthz":
                await send_response(client_writer, "200 OK", "text/plain", b"ok\n")
                return
            if local == "/status":
                pid = capy_pid()
                body = json.dumps({"ok": True, "capy": pid is not None, "capy_pid": pid,
                                   "novnc": landing_url(prefix)}).encode("utf-8")
                await send_response(client_writer, "200 OK", "application/json", body)
                return
            if local == "/restart":
                ok, msg = do_restart()
                await send_response(client_writer, "200 OK" if ok else "500 Internal Server Error",
                                    "text/plain", (msg + "\n").encode("utf-8"))
                return

        try:
            backend_reader, backend_writer = await asyncio.open_connection(BACKEND_HOST, BACKEND_PORT)
        except Exception as exc:
            body = ("502 Bad Gateway: %s" % exc).encode()
            client_writer.write(
                b"HTTP/1.1 502 Bad Gateway\r\nContent-Type: text/plain\r\nContent-Length: "
                + str(len(body)).encode()
                + b"\r\nConnection: close\r\n\r\n"
                + body
            )
            try:
                await client_writer.drain()
            except Exception:
                pass
            client_writer.close()
            return

        try:
            backend_writer.write(rewrite_head(head[:-4], upgrade, prefix))
            await backend_writer.drain()
        except Exception:
            backend_writer.close()
            client_writer.close()
            return

        await asyncio.gather(pump(client_reader, backend_writer), pump(backend_reader, client_writer))
        try:
            client_writer.close()
        except Exception:
            pass

    return handle


async def main() -> None:
    servers = []
    if TCP_PORT > 0:
        tcp_server = await asyncio.start_server(
            make_handler(""), host=TCP_BIND or "0.0.0.0", port=TCP_PORT, limit=HEADER_LIMIT
        )
        servers.append(tcp_server)
        print("gateway listening on tcp %s:%d -> %s:%d"
              % (TCP_BIND or "0.0.0.0", TCP_PORT, BACKEND_HOST, BACKEND_PORT), flush=True)
    if SOCK_PATH:
        if os.path.exists(SOCK_PATH):
            os.unlink(SOCK_PATH)
        parent = os.path.dirname(SOCK_PATH)
        if parent and not os.path.isdir(parent):
            os.makedirs(parent, exist_ok=True)
        unix_server = await asyncio.start_unix_server(
            make_handler(PREFIX), path=SOCK_PATH, limit=HEADER_LIMIT
        )
        os.chmod(SOCK_PATH, 0o660)
        servers.append(unix_server)
        print("gateway listening on %s -> %s:%d prefix=%s (ports_file=%s)"
              % (SOCK_PATH, BACKEND_HOST, BACKEND_PORT, PREFIX, PORTS_FILE or "-"), flush=True)
    if not servers:
        raise SystemExit("gateway: nothing to listen on (set CAPY_GW_PORT or CAPY_GW_SOCK)")

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:
            pass
    await stop.wait()
    for server in servers:
        server.close()
    if SOCK_PATH:
        try:
            os.unlink(SOCK_PATH)
        except OSError:
            pass


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        sys.exit(0)
