// LAN reverse proxy for the Alma server on fnOS.
//
// Alma's server listens on 127.0.0.1 only (electron/server.ts and
// server-go/cmd/alma-server/main.go both bind loopback). A fnOS app's port
// service is reached from the browser at http://<nas>:<service_port>, so this
// proxy listens on all interfaces and forwards HTTP and WebSocket traffic to
// the loopback server.
//
// Alma's origin guard accepts a request only when its Host/Origin match the
// server's own address (electron/origin-guard.ts). The proxy rewrites Host and
// Origin to the loopback authority so the web UI works under any LAN host.
import http from 'node:http';
import net from 'node:net';

const listenHost = process.env.ALMA_PROXY_HOST || '0.0.0.0';
const listenPort = Number(process.env.ALMA_PROXY_PORT || process.env.TRIM_SERVICE_PORT || 23001);
const upstreamHost = '127.0.0.1';
const upstreamPort = Number(process.env.ALMA_UPSTREAM_PORT || listenPort + 1);
const authority = `${upstreamHost}:${upstreamPort}`;
const origin = `http://${authority}`;
const referer = `${origin}/`;

function rewriteHeaders(headers) {
    const out = {};
    for (const [key, value] of Object.entries(headers)) {
        const lower = key.toLowerCase();
        if (lower === 'host') {
            out[key] = authority;
        } else if (lower === 'origin') {
            out[key] = origin;
        } else if (lower === 'referer') {
            out[key] = referer;
        } else {
            out[key] = value;
        }
    }
    return out;
}

const server = http.createServer((req, res) => {
    const upstream = http.request(
        {
            host: upstreamHost,
            port: upstreamPort,
            method: req.method,
            path: req.url,
            headers: rewriteHeaders(req.headers),
        },
        upRes => {
            res.writeHead(upRes.statusCode || 502, upRes.headers);
            upRes.pipe(res);
        }
    );
    upstream.on('error', error => {
        if (!res.headersSent) {
            res.writeHead(502, { 'content-type': 'text/plain; charset=utf-8' });
        }
        res.end(`Alma is not ready: ${error.message}\n`);
    });
    req.on('error', () => upstream.destroy());
    req.pipe(upstream);
});

server.on('upgrade', (req, socket, head) => {
    const upstream = net.connect(upstreamPort, upstreamHost, () => {
        const lines = [`${req.method} ${req.url} HTTP/1.1`];
        for (let i = 0; i < req.rawHeaders.length; i += 2) {
            const key = req.rawHeaders[i];
            const value = req.rawHeaders[i + 1];
            const lower = key.toLowerCase();
            if (lower === 'host') lines.push(`${key}: ${authority}`);
            else if (lower === 'origin') lines.push(`${key}: ${origin}`);
            else if (lower === 'referer') lines.push(`${key}: ${referer}`);
            else lines.push(`${key}: ${value}`);
        }
        upstream.write(`${lines.join('\r\n')}\r\n\r\n`);
        if (head && head.length > 0) upstream.write(head);
        upstream.pipe(socket);
        socket.pipe(upstream);
    });
    const close = () => {
        socket.destroy();
        upstream.destroy();
    };
    upstream.on('error', close);
    socket.on('error', close);
});

server.on('error', error => {
    console.error(`[alma-proxy] listen ${listenHost}:${listenPort} failed: ${error.message}`);
    process.exit(1);
});

server.listen(listenPort, listenHost, () => {
    console.log(`[alma-proxy] http://${listenHost}:${listenPort} -> http://${authority}`);
});
