# Patched Go server: all agents installable from domestic sources

The fnOS package replaces the official `go/alma-server` with a build of the
upstream `yetone/alma` `v0.4.3193` source with a minimal patch
(`agent-recipes-mirror.patch`), so Alma's "编程智能体" page offers every agent
Alma supports and installs them from sources reachable in mainland China
instead of the region-blocked vendor URLs.

## What changes

- `server-go/internal/herdr/agentsetup.go` — `AgentRecipes` now covers all 10
  herdr kinds (claude, codex, pi, omp, amp, opencode, devin, hermes, agy, grok)
  and every `SHURL` points at the package's local script mirror
  `http://127.0.0.1:23003/install/<kind>.sh` (served by `app/agent-mirror.mjs`).
- `server-go/internal/herdr/agentupdates.go` — `Lines()` lists every kind in
  `taskAgents` (no longer filtered to installed/installable).
- `server-go/internal/herdr/g57idle.go` — the idle-state `installable` list
  names all 10 kinds.

Everything else (API, UI, version string `0.4.3193`) is unchanged.

## Install sources per agent (scripts in `app/agent-scripts/`)

| kind | source |
| --- | --- |
| claude | npm `@anthropic-ai/claude-code` @ https://registry.npmmirror.com |
| codex | npm `@openai/codex` @ npmmirror |
| pi | npm `@earendil-works/pi-coding-agent` @ npmmirror |
| omp | npm `@oh-my-pi/pi-coding-agent` @ npmmirror |
| amp | npm `@ampcode/cli` @ npmmirror |
| opencode | npm `opencode-ai` @ npmmirror |
| grok | npm `@xai-official/grok@1.0.121` @ npmmirror |
| devin | https://static.devin.ai/cli/current/manifest.json → `~/.local/bin/devin` |
| agy | https://antigravity-cli-auto-updater-974169037036.us-central1.run.app/manifests/linux_{amd64,arm64}.json → `~/.local/bin/agy` |
| hermes | https://hermesagent.com/install.sh (needs Python/uv) |

npm installs land in `$NPM_CONFIG_PREFIX/bin` = `$TRIM_PKGHOME/.npm-global/bin`
(on Alma's augmented PATH and probed by `command -v`); native CLIs in
`$HOME/.local/bin`. The solver `alma-agents` (`app/bin/alma-agents`) offers the
same list from a shell.

## How the binaries were built

```sh
git clone --depth 1 --branch v0.4.3193 --filter=blob:none --sparse https://github.com/yetone/alma.git
cd alma/server-go && git sparse-checkout set server-go
git apply fnos/patches/agent-recipes-mirror.patch   # from the repo root
cd server-go
# Go 1.26.0, GOPROXY=https://goproxy.cn,direct
CGO_ENABLED=0 GOOS=linux GOARCH=amd64 go build -trimpath \
  -ldflags="-s -w -X main.buildVersion=0.4.3193" -o alma-server-amd64 ./cmd/alma-server
CGO_ENABLED=0 GOOS=linux GOARCH=arm64 go build -trimpath \
  -ldflags="-s -w -X main.buildVersion=0.4.3193" -o alma-server-arm64 ./cmd/alma-server
```

`fnos/build.py` replaces `app/server/<arch>/go/alma-server` with
`fnos/.build/patched/alma-server-linux-{x64,arm64}` when present (the binaries
are kept in `.build/`, not in the source tree).

## Rollback

Delete `fnos/.build/patched/` and rebuild: `build.py` then leaves the official
`go/alma-server` untouched. `verify.py` will fail its patched-binary assertion
(`127.0.0.1:23003/install/` string) — remove that check too if reverting.
Also revert the `app/agent-mirror.mjs` start/stop lines and the
`agent-scripts` copy in `build.py`/`cmd/main` to the previous revision.
