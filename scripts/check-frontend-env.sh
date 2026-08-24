#!/usr/bin/env sh
# Guards against the frontend container quietly regaining access to
# backend-only secrets. It used to inherit the entire root .env via
# `env_file: .env` — XBOX_CLIENT_SECRET, IGDB_CLIENT_SECRET, DATABASE_URL
# and friends, none of which any Next.js route in frontend/ reads. Checks
# `docker compose config`'s *structure*, not real secret values, so it needs
# no real .env populated to run — CI has none.
set -e
cd "$(git rev-parse --show-toplevel 2>/dev/null || echo .)"

FORBIDDEN="XBOX_CLIENT_ID XBOX_CLIENT_SECRET IGDB_CLIENT_ID IGDB_CLIENT_SECRET DATABASE_URL REDIS_URL OLLAMA_BASE_URL OLLAMA_MODEL CATALOG_SIZE MODELS_DIR"

CONFIG=$(docker compose config 2>/dev/null)
# Isolate the frontend service's own block: from its "  frontend:" header up
# to (not including) the next top-level "  <service>:" line.
FRONTEND_BLOCK=$(printf '%s\n' "$CONFIG" | awk '
  /^  frontend:/ { infrontend=1 }
  infrontend && /^  [a-z][a-zA-Z_-]*:/ && !/^  frontend:/ { infrontend=0 }
  infrontend { print }
')

if [ -z "$FRONTEND_BLOCK" ]; then
  echo "FAIL: could not find a frontend service in \`docker compose config\` output."
  exit 1
fi

FAILED=0
for var in $FORBIDDEN; do
  if printf '%s\n' "$FRONTEND_BLOCK" | grep -qE "^\s*${var}:"; then
    echo "FAIL: frontend service exposes \$${var}, a backend-only secret."
    FAILED=1
  fi
done

if [ "$FAILED" -eq 0 ]; then
  echo "OK: frontend service's environment stays scoped to what it actually reads."
fi
exit $FAILED
