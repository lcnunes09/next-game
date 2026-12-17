#!/usr/bin/env bash
# Pull the latest main and rebuild the running NextGame stack.
# Kept as its own entry point for the next-game-update command; the logic
# lives in scripts/next-game.
set -euo pipefail
exec "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/next-game" update "$@"
