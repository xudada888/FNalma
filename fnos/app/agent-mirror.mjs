#!/usr/bin/env node
// Local mirror of the agent install scripts, served to Alma's patched Go
// server (http://127.0.0.1:23003/install/<kind>.sh) so "install" in the UI
// uses domestic sources instead of the region-blocked vendor URLs.
//
//   node agent-mirror.mjs [port]

import fs from 'node:fs';
import http from 'node:http';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const SCRIPTS = path.join(HERE, 'agent-scripts');
const PORT = Number(process.argv[2] || process.env.ALMA_AGENT_MIRROR_PORT || 23003);
const HOST = '127.0.0.1';

const server = http.createServer((req, res) => {
    const url = new URL(req.url || '/', `http://${HOST}:${PORT}`);
    const m = /^\/install\/([a-z0-9-]+)\.sh$/.exec(url.pathname);
    if (req.method === 'GET' && m) {
        const file = path.join(SCRIPTS, `${m[1]}.sh`);
        if (fs.existsSync(file)) {
            const body = fs.readFileSync(file);
            res.writeHead(200, { 'content-type': 'text/x-shellscript; charset=utf-8', 'content-length': body.length });
            res.end(body);
            return;
        }
    }
    if (url.pathname === '/health') {
        res.writeHead(200, { 'content-type': 'text/plain' });
        res.end('ok\n');
        return;
    }
    if (req.method === 'GET' && url.pathname === '/install') {
        const kinds = fs.readdirSync(SCRIPTS).filter(f => f.endsWith('.sh')).map(f => f.slice(0, -3)).sort();
        const body = JSON.stringify({ kinds });
        res.writeHead(200, { 'content-type': 'application/json', 'content-length': Buffer.byteLength(body) });
        res.end(body);
        return;
    }
    res.writeHead(404, { 'content-type': 'text/plain' });
    res.end('not found\n');
});

server.listen(PORT, HOST, () => {
    console.log(`agent-mirror listening on http://${HOST}:${PORT}`);
});
