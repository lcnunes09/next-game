#!/usr/bin/env sh
# Full gate matching CI: run before push so PRs don't fail on lint/unit/e2e/a11y.
# E2E and a11y start their own app on a dedicated port with throwaway secrets
# (frontend/playwright.config.ts), so no .env, 1Password session or running server is needed.
# When running in CI (e.g. Dependabot lock-sync pushing to a PR branch), skip the gate:
# the runner has no .venv and no dev server, and the workflow's own jobs run tests.

set -e
if [ -n "${GITHUB_ACTIONS}" ] || [ "${CI}" = "true" ]; then
  echo "CI detected — skipping pre-push gate (no .venv / dev server). Workflow jobs will run tests."
  exit 0
fi

cd "$(git rev-parse --show-toplevel 2>/dev/null || echo .)"

echo "── Comment/docstring style check ──"
bash scripts/check-comments.sh

echo "── Frontend lint ──"
npm run lint

echo "── Frontend unit + integration (coverage) ──"
npm run test:coverage

echo "── Backend tests (coverage) ──"
npm run test:backend:coverage

echo "── E2E (Playwright) ──"
# Unset CI so Playwright runs Chromium only locally (CI job sets CI=1 and runs full browser matrix).
# Color env conflicts (NO_COLOR vs FORCE_COLOR) are handled in frontend/playwright-env.cjs.
CI= npm run test:e2e 2>&1 || {
  echo ""
  echo "E2E failed. The gate starts its own app on port 3100; check that the port is free."
  exit 1
}

echo "── Accessibility (axe WCAG 2.1 AA) ──"
CI= npm run test:a11y 2>&1 || {
  echo ""
  echo "A11y failed. The gate starts its own app on port 3100; check that the port is free."
  exit 1
}

echo ""
echo "All gates passed. Safe to push."
