#!/usr/bin/env sh
# Full gate matching CI: run before push so PRs don't fail on lint/unit/e2e/a11y.
# E2E and a11y require the app running: cd frontend && npm run dev (then run this from another terminal).

set -e
cd "$(git rev-parse --show-toplevel 2>/dev/null || echo .)"

echo "── Frontend lint ──"
npm run lint

echo "── Frontend unit + integration (coverage) ──"
npm run test:coverage

echo "── Backend tests (coverage) ──"
npm run test:backend:coverage

echo "── E2E (Playwright) ──"
npm run test:e2e 2>&1 || {
  echo ""
  echo "E2E failed. If the app was not running, start it and try again:"
  echo "  cd frontend && npm run dev"
  echo "  Then run this gate again (or push again) from another terminal."
  exit 1
}

echo "── Accessibility (axe WCAG 2.1 AA) ──"
npm run test:a11y 2>&1 || {
  echo ""
  echo "A11y failed. If the app was not running, start it and try again:"
  echo "  cd frontend && npm run dev"
  echo "  Then run this gate again (or push again) from another terminal."
  exit 1
}

echo ""
echo "All gates passed. Safe to push."
