#!/usr/bin/env node
// Install Alma's supported coding agents from domestic sources.
//
//   alma-agents list
//   alma-agents install <kind...|all>
//
// npm packages come from NPM_CONFIG_REGISTRY (default npmmirror) and install
// into NPM_CONFIG_PREFIX/bin (default ~/.npm-global/bin), both folders Alma
// probes for installed agents. Native CLIs (agy, devin) come from their
// vendor manifests that are reachable from mainland China.

import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

const HOME = process.env.HOME || os.homedir();
const REGISTRY = process.env.NPM_CONFIG_REGISTRY || 'https://registry.npmmirror.com';
const PREFIX = process.env.NPM_CONFIG_PREFIX || path.join(HOME, '.npm-global');
const LOCAL_BIN = path.join(HOME, '.local', 'bin');

const NPM_AGENTS = {
    claude: { name: 'Claude Code', pkg: '@anthropic-ai/claude-code', bin: 'claude' },
    codex: { name: 'Codex', pkg: '@openai/codex', bin: 'codex' },
    pi: { name: 'pi', pkg: '@earendil-works/pi-coding-agent', bin: 'pi' },
    omp: { name: 'omp', pkg: '@oh-my-pi/pi-coding-agent', bin: 'omp' },
    amp: { name: 'Amp', pkg: '@ampcode/cli', bin: 'amp' },
    opencode: { name: 'OpenCode', pkg: 'opencode-ai', bin: 'opencode' },
    grok: { name: 'Grok Build', pkg: '@xai-official/grok@1.0.121', bin: 'grok' },
    'acp-extension-claude': { name: 'Claude ACP', pkg: 'acp-extension-claude', bin: 'acp-extension-claude' },
    'codex-acp': { name: 'Codex ACP', pkg: '@agentclientprotocol/codex-acp', bin: 'codex-acp' },
    gemini: { name: 'Gemini CLI', pkg: '@google/gemini-cli', bin: 'gemini' },
    commandcode: { name: 'Command Code', pkg: 'command-code', bin: 'commandcode' },
    dsh: { name: 'DeepSeek Harness', pkg: '@deepseek-ai/dsh', bin: 'dsh' },
    'agy-acp': { name: 'Antigravity ACP', pkg: 'agy-acp', bin: 'agy-acp' },
    'pi-acp': { name: 'pi ACP', pkg: 'pi-acp', bin: 'pi-acp' },
};

const NATIVE_AGENTS = {
    agy: {
        name: 'Antigravity',
        bin: 'agy',
        manifest: () => `https://antigravity-cli-auto-updater-974169037036.us-central1.run.app/manifests/linux_${process.arch === 'arm64' ? 'arm64' : 'amd64'}.json`,
        platformId: () => (process.arch === 'arm64' ? 'linux_arm64' : 'linux_amd64'),
        member: 'antigravity',
    },
    devin: {
        name: 'Devin',
        bin: 'devin',
        manifest: () => 'https://static.devin.ai/cli/current/manifest.json',
        platformId: () => (process.arch === 'arm64' ? 'aarch64-unknown-linux' : 'x86_64-unknown-linux'),
        member: 'devin',
    },
};

const MANUAL_AGENTS = {
    hermes: {
        name: 'Hermes',
        note: 'needs Python 3.14 + uv: curl -fsSL https://hermesagent.com/install.sh | bash (not automated)',
    },
};

function which(bin) {
    for (const dir of `${PREFIX}/bin:${LOCAL_BIN}:${process.env.PATH || ''}`.split(':')) {
        if (dir && fs.existsSync(path.join(dir, bin))) return path.join(dir, bin);
    }
    return '';
}

function status(kind) {
    const spec = NPM_AGENTS[kind] || NATIVE_AGENTS[kind] || MANUAL_AGENTS[kind];
    if (!spec) return 'unknown';
    const found = which(spec.bin || kind);
    return found ? `installed (${found})` : 'not installed';
}

function list() {
    const rows = [];
    for (const [kind, spec] of Object.entries(NPM_AGENTS)) {
        rows.push([kind, spec.name, `npm ${spec.pkg} @ ${REGISTRY}`, status(kind)]);
    }
    for (const [kind, spec] of Object.entries(NATIVE_AGENTS)) {
        rows.push([kind, spec.name, spec.manifest(), status(kind)]);
    }
    for (const [kind, spec] of Object.entries(MANUAL_AGENTS)) {
        rows.push([kind, spec.name, spec.note, status(kind)]);
    }
    for (const r of rows) console.log(r[0].padEnd(22), r[1].padEnd(18), r[3].padEnd(22), r[2]);
}

function npmInstall(kinds) {
    const specs = kinds.map(k => NPM_AGENTS[k].pkg);
    fs.mkdirSync(path.join(PREFIX, 'bin'), { recursive: true });
    const cmd = process.platform === 'win32' ? 'npm.cmd' : 'npm';
    const args = ['install', '--global', '--no-audit', '--no-fund', '--loglevel=error', ...specs];
    console.log(`$ npm install --global ${specs.join(' ')}`);
    const r = spawnSync(cmd, args, {
        stdio: 'inherit',
        env: { ...process.env, NPM_CONFIG_REGISTRY: REGISTRY, npm_config_registry: REGISTRY, NPM_CONFIG_PREFIX: PREFIX, npm_config_prefix: PREFIX },
    });
    if (r.status !== 0) {
        console.error(`npm install failed (exit ${r.status})`);
        return false;
    }
    return true;
}

async function download(url, dest) {
    const res = await fetch(url, { redirect: 'follow' });
    if (!res.ok) throw new Error(`HTTP ${res.status} for ${url}`);
    const data = Buffer.from(await res.arrayBuffer());
    fs.writeFileSync(dest, data);
}

async function nativeInstall(kind) {
    const spec = NATIVE_AGENTS[kind];
    console.log(`== ${spec.name} (${kind}) from ${spec.manifest()}`);
    const res = await fetch(spec.manifest(), { redirect: 'follow' });
    if (!res.ok) throw new Error(`HTTP ${res.status} for manifest`);
    const info = await res.json();
    let url = info.url;
    if (info.platforms && info.platforms[spec.platformId()]) url = info.platforms[spec.platformId()].url;
    if (typeof url !== 'string' || !url) throw new Error('manifest has no download URL');
    const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'alma-agent-'));
    const tgz = path.join(tmp, 'pkg.tar.gz');
    await download(url, tgz);
    const ext = path.join(tmp, 'x');
    fs.mkdirSync(ext, { recursive: true });
    const tar = spawnSync('tar', ['-xzf', tgz, '-C', ext], { stdio: 'inherit' });
    if (tar.status !== 0) throw new Error('tar failed');
    const find = (dir) => {
        for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
            const p = path.join(dir, e.name);
            if (e.isDirectory()) {
                const hit = find(p);
                if (hit) return hit;
            } else if (e.name === spec.member) {
                return p;
            }
        }
        return '';
    };
    const found = find(ext);
    if (!found) throw new Error(`${spec.member} not found in the archive`);
    fs.mkdirSync(LOCAL_BIN, { recursive: true });
    const dest = path.join(LOCAL_BIN, spec.bin);
    fs.copyFileSync(found, dest);
    fs.chmodSync(dest, 0o755);
    fs.rmSync(tmp, { recursive: true, force: true });
    console.log(`installed ${dest}`);
}

async function install(kinds) {
    let ok = true;
    const npmKinds = kinds.filter(k => NPM_AGENTS[k]);
    const nativeKinds = kinds.filter(k => NATIVE_AGENTS[k]);
    for (const k of kinds) {
        if (!NPM_AGENTS[k] && !NATIVE_AGENTS[k] && !MANUAL_AGENTS[k]) {
            console.error(`unknown agent: ${k}`);
            ok = false;
        }
    }
    if (npmKinds.length) ok = npmInstall(npmKinds) && ok;
    for (const k of nativeKinds) {
        try {
            await nativeInstall(k);
        } catch (e) {
            console.error(`${k}: ${e.message}`);
            ok = false;
        }
    }
    for (const k of kinds.filter(k => MANUAL_AGENTS[k])) {
        console.log(`${k}: ${MANUAL_AGENTS[k].note}`);
    }
    for (const k of kinds) {
        if (NPM_AGENTS[k] || NATIVE_AGENTS[k]) console.log(`${k}: ${status(k)}`);
    }
    process.exitCode = ok ? 0 : 1;
}

const argv = process.argv.slice(2);
const cmd = argv[0] || 'list';
if (cmd === 'list') {
    list();
} else if (cmd === 'install') {
    let kinds = argv.slice(1);
    if (!kinds.length || kinds.includes('all')) {
        kinds = [...Object.keys(NPM_AGENTS), ...Object.keys(NATIVE_AGENTS)];
    }
    await install(kinds);
} else {
    console.log('usage: alma-agents list | install <kind...|all>');
    process.exitCode = 2;
}
