#!/usr/bin/env bash
# Stop the whole Capy headless GUI stack, including every child process.
# Safe to run when nothing is running (idempotent).

set -euo pipefail
. "$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)/common.sh"

stop_all
echo "capy-gui: stopped"
