#!/bin/sh
# Install opencode from the npmmirror registry (China-direct).
set -eu
export NPM_CONFIG_REGISTRY="${NPM_CONFIG_REGISTRY:-https://registry.npmmirror.com}"
export npm_config_registry="$NPM_CONFIG_REGISTRY"
export NPM_CONFIG_PREFIX="${NPM_CONFIG_PREFIX:-$HOME/.npm-global}"
export npm_config_prefix="$NPM_CONFIG_PREFIX"
echo "Installing opencode-ai from $NPM_CONFIG_REGISTRY"
npm install --global --no-audit --no-fund --loglevel=error opencode-ai
