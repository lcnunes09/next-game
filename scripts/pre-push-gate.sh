#!/usr/bin/env sh
# Full gate matching CI: run before push so PRs don't fail on lint/unit/e2e/a11y.
# E2E and a11y require the app running: cd frontend && npm run dev (then run this from another terminal).
# When running in CI (e.g. Dependabot lock-sync pushing to a PR branch), skip the gate:
# the runner has no .venv and no dev server, and the workflow's own jobs run tests.

set -e
if [ -n "${GITHUB_ACTIONS}" ] || [ "${CI}" = "true" ]; then
  echo "CI detected — skipping pre-push gate (no .venv / dev server). Workflow jobs will run tests."
  exit 0
fi

cd "$(git rev-parse --show-toplevel 2>/dev/null || echo .)"

echo "── Frontend lint ──"
npm run lint

echo "── Frontend unit + integration (coverage) ──"
npm run test:coverage

echo "── Backend tests (coverage) ──"
npm run test:backend:coverage

echo "── E2E (Playwright) ──"
# Next.js dev defaults to port 3000; Playwright default baseURL is 3001 — align so gate works with 'npm run dev'.
# Unset CI so Playwright runs Chromium only locally (CI job sets CI=1 and runs full browser matrix).
# NODE_OPTIONS=--no-warnings: silence Node NO_COLOR vs FORCE_COLOR when npm/playwright set both.
BASE_URL="${BASE_URL:-http://localhost:3000}" CI= NODE_OPTIONS=--no-warnings env -u FORCE_COLOR -u NO_COLOR npm run test:e2e 2>&1 || {
  echo ""
  echo "E2E failed. If the app was not running, start it and try again:"
  echo "  cd frontend && npm run dev"
  echo "  Then run this gate again (or push again) from another terminal."
  exit 1
}

echo "── Accessibility (axe WCAG 2.1 AA) ──"
BASE_URL="${BASE_URL:-http://localhost:3000}" CI= NODE_OPTIONS=--no-warnings env -u FORCE_COLOR -u NO_COLOR npm run test:a11y 2>&1 || {
  echo ""
  echo "A11y failed. If the app was not running, start it and try again:"
  echo "  cd frontend && npm run dev"
  echo "  Then run this gate again (or push again) from another terminal."
  exit 1
}

echo ""
echo "All gates passed. Safe to push."
