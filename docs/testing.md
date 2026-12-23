# Testing Guide

NextGame follows a **Test-Driven Development** workflow with tests at every layer. The goal is ≥ 80% meaningful coverage — tests verify real behaviour, not just that code runs.

---

## Test Pyramid

```
E2E + BDD (Playwright + Gherkin)          ~15%  — full user flows, accessibility
Integration (pytest API · Next.js routes)  ~25%  — HTTP contracts, DB interactions
Unit (Vitest · React Testing Library · pytest)  ~60%  — pure logic, components, schemas
```

---

## Directory Layout

```
frontend/tests/
├── unit/
│   ├── components/     # React Testing Library component tests
│   └── lib/            # api.ts, statuses.ts utility tests
├── integration/
│   └── api-routes/     # Next.js proxy, auth callback, session handler
└── e2e/
    ├── features/       # Gherkin .feature files (auth, library, recs, chat, a11y)
    └── *.spec.ts       # Playwright step implementations

backend/tests/
├── unit/
│   ├── recommender/    # content_model.py, hybrid.py
│   ├── services/       # rag.py, embeddings.py, steam_reviews.py
│   └── test_schemas.py
├── integration/
│   ├── api/            # FastAPI route tests (httpx AsyncClient)
│   ├── test_bdd_library.py
│   └── test_bdd_recommendations.py
└── features/           # Gherkin .feature files for backend BDD
```

---

## Running Tests

### Frontend

```bash
cd frontend

npm test                  # unit + integration (single run)
npm run test:watch        # watch mode — re-runs on save (TDD inner loop)
npm run test:coverage     # with coverage report (must hit 80% gates)
npm run test:e2e          # Playwright E2E (starts its own app on :3100)
npm run test:e2e:headed   # E2E with browser visible
npm run test:e2e:ui       # Playwright UI mode (interactive)
npm run test:a11y         # axe-core WCAG 2.1 AA accessibility scans only
npm run test:new MyComponent  # scaffold a failing test file (TDD red phase)
```

> **Note:** E2E and accessibility tests start their own app on `http://localhost:3100` with throwaway secrets, so no `.env` or running server is needed. Stop a local `npm run dev` first: both use `frontend/.next`. On Linux distributions Playwright does not list yet, install the browser with `PLAYWRIGHT_HOST_PLATFORM_OVERRIDE=<nearest supported platform> npx playwright install --with-deps chromium`.

### AI chat

The chat has its own harness (golden questions, error paths, prompt size, a real-model run): see [chat-testing.md](chat-testing.md).

### Backend

Make sure the virtual environment is active before running tests:

```bash
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt   # includes pytest and test plugins
```

Then run the tests:

```bash
python -m pytest tests/                          # full suite
python -m pytest tests/unit/                     # unit tests only
python -m pytest tests/integration/             # integration tests only
python -m pytest tests/ --cov=. --cov-report=term-missing  # with coverage
python -m pytest tests/ -x                      # stop on first failure
python -m pytest tests/ -k "library"            # filter by name
```

**No running database required** — tests use an **in-memory SQLite** database with `StaticPool`, so the full suite runs in seconds without Docker.

---

## Coverage Thresholds

```
Frontend (Vitest / v8): lines 80%, functions 80%, branches 75%, statements 80%
Backend (pytest-cov): lines 80% (fail_under = 80)
```

Coverage is reported for `components/`, `lib/`, `app/api/`, and `proxy.ts` on the frontend. `components/ui/` and `PerformancePanel.tsx` are excluded.

---

## Testing Tools

| Layer | Frontend | Backend |
|-------|----------|---------|
| Unit runner | Vitest | pytest |
| Component tests | @testing-library/react | — |
| API mocking | msw (Mock Service Worker) | respx |
| E2E / browser | Playwright | — |
| BDD / Gherkin | feature files + Playwright | pytest-bdd |
| Accessibility | @axe-core/playwright | — |
| Coverage | v8 (via Vitest) | pytest-cov |

---

## BDD Feature Files

Human-readable scenarios live alongside the tests and describe exactly what is covered:

- `frontend/tests/e2e/features/` — auth, library, recommendations, chat, settings, accessibility
- `backend/tests/features/` — library API, recommendations API

Example:

```gherkin
Feature: Game Library
  Scenario: Library loads with synced games
    Given I am logged in as a Steam user
    When I navigate to the Library page
    Then I should see my synced games in a grid
```

---

## Accessibility Testing

Every page is audited with `@axe-core/playwright` for WCAG 2.1 AA compliance as part of the E2E suite:

- All interactive elements have accessible names
- Status tabs use `role="tablist"` + `aria-selected`
- Keyboard navigation: Tab → Enter to open modal → Escape to close
- Color contrast on status badges and match percentage chips

Run accessibility tests in isolation:

```bash
cd frontend && npm run test:a11y
```

---

## TDD Workflow

```bash
# 1. Scaffold a failing test (RED)
cd frontend && npm run test:new GameDetailModal

# 2. Watch mode — see it fail, implement, see it pass (GREEN)
npm run test:watch

# 3. Coverage gate — confirm you haven't dropped below 80%
npm run test:coverage
```

Pre-commit hooks (Husky + lint-staged) block commits if tests fail on staged files.

---

## CI Pipeline

GitHub Actions runs on every push and PR (`.github/workflows/test.yml`):

| Job | Trigger | What runs |
|-----|---------|-----------|
| `frontend-lint` | every PR | ESLint + TypeScript check |
| `frontend-unit` | every PR | Vitest + coverage gate |
| `backend-unit` | every PR | pytest + coverage gate |

**Full validation is manual:** In the repo go to **Actions** → **Test Suite (Full)** → **Run workflow**. That runs E2E (Playwright), accessibility (axe), Docker build, and npm/pip audit.

Local **pre-push** still runs the full gate (lint, unit, backend, E2E, a11y) so you don't open PRs that would fail a full run.

---

## Writing Tests

### Frontend Component Tests

Use React Testing Library to test components:

```typescript
import { render, screen } from "@testing-library/react"
import { GameCard } from "@/components/GameCard"

describe("GameCard", () => {
  it("renders game name", () => {
    const userGame = { game: { name: "Portal 2" }, playtime_minutes: 120 }
    render(<GameCard userGame={userGame} />)
    expect(screen.getByText("Portal 2")).toBeInTheDocument()
  })
})
```

### Backend API Tests

Use httpx AsyncClient to test FastAPI routes:

```python
from httpx import AsyncClient
from main import app

async def test_get_library(client: AsyncClient):
    response = await client.get("/api/library/76561198000000001")
    assert response.status_code == 200
    assert isinstance(response.json(), list)
```

### E2E Tests

Use Playwright to test full user flows:

```typescript
import { test, expect } from "@playwright/test"

test("user can sign in with Steam", async ({ page }) => {
  await page.goto("/")
  await page.click("text=Sign in with Steam")
  // ... Steam OpenID flow ...
  await expect(page).toHaveURL("/library")
})
```

---

## Test Best Practices

1. **Test behaviour, not implementation** — verify what the user sees/experiences, not internal state
2. **Arrange-Act-Assert** — set up data, perform action, verify result
3. **One assertion per test** (when possible) — makes failures easier to diagnose
4. **Name the behavior, not the incident** — `it("shows error when API fails")` not `it("test 1")` or `it("reproduces the live bug and confirms the fix")`
5. **Mock external dependencies** — don't call real Steam/IGDB APIs in tests
6. **Keep tests fast** — unit tests should run in milliseconds, full suite in seconds
7. **Don't test framework code** — trust that React/FastAPI work, test your logic

---

## Debugging Tests

### Frontend

```bash
# Run a single test file
npx vitest run tests/unit/components/GameCard.test.tsx

# Run tests matching a pattern
npx vitest run -t "GameCard"

# Debug in watch mode
npm run test:watch
```

### Backend

```bash
# Run a single test file
python -m pytest tests/unit/recommender/test_content_model.py

# Run tests matching a pattern
python -m pytest tests/ -k "library"

# Stop on first failure
python -m pytest tests/ -x

# Verbose output
python -m pytest tests/ -v
```

### Embedder memory

The embedder service tests (`tests/unit/services/test_embedder_service.py`,
`test_embeddings_remote.py`) start a real child process that runs the real
worker loop around a small stand-in model, so they need no PyTorch and no model
files. To measure the actual memory saving, run this where the model is
installed (Linux only; it prints a table and exits non-zero if the service does
not save memory):

```bash
docker compose exec backend python tools/measure_embedder_memory.py
# or, from a checkout with the model cached locally:
cd backend && python tools/measure_embedder_memory.py
```

### E2E

```bash
# Run with browser visible
npm run test:e2e:headed

# Interactive UI mode
npm run test:e2e:ui

# Run a single spec
npx playwright test tests/e2e/library.spec.ts
```

---

## Further Reading

- [Development Guide](development.md) — Local setup and workflows
- [Architecture Overview](architecture.md) — System design
- [Project Structure](project-structure.md) — File organization
