# Testing Strategy

NextGame uses a **test-first mindset where practical** and maintains tests at every layer. The goal is ≥ 80% meaningful coverage — tests verify real behavior, not just that code runs.

---

## Test Pyramid

```
E2E (Playwright)                              ~5%   — critical user flows, real app stack
Browser Integration (Playwright + mocks)     ~10%   — UI behavior, mocked backend
API Integration (pytest · Next.js routes)    ~25%   — HTTP contracts, DB interactions
Unit (Vitest · React Testing Library · pytest) ~60% — pure logic, components, schemas
```

This distribution is **roughly aligned to** industry best practices (Fowler's test pyramid, Playwright/Cypress guidance): **many fast unit tests, fewer slow browser tests**. These percentages represent target balance, not compliance metrics — optimize for risk coverage, not exact ratios.

---

## Test Layer Definitions

### Unit Tests (~60%)

**Purpose**: Test individual functions, components, and modules in isolation.

**Frontend**:
- React components (React Testing Library)
- Utility functions (`lib/api.ts`, `lib/statuses.ts`)
- Type validation

**Backend**:
- Pure functions (recommender logic, embeddings, RAG)
- Pydantic schemas
- Business logic

**Characteristics**:
- ✅ Fast (milliseconds)
- ✅ No external dependencies
- ✅ High coverage of edge cases
- ✅ Easy to debug

---

### API Integration Tests (~25%)

**Purpose**: Test application boundaries below the browser, including route handling, serialization, persistence, and query behavior.

**Frontend**:
- Next.js API routes (`/api/proxy/*`, `/api/session`, `/api/auth/*`)
- Request/response validation
- Error handling
- HTTP contract verification

**Backend**:
- FastAPI route handlers
- SQLAlchemy queries and database integration
- Pydantic serialization
- Database constraints and persistence behavior

**Characteristics**:
- ✅ Use in-memory SQLite (backend) or mocked fetch (frontend)
- ✅ Fast (seconds for full suite)
- ✅ No real external APIs
- ✅ Deterministic
- ✅ Verify both HTTP contracts and database persistence

> **Note**: This layer intentionally groups HTTP contract tests and database interaction tests together as **application-boundary tests below the browser**. Both validate how the application interacts with external boundaries (HTTP clients, persistence layer) without requiring a full deployed stack.

---

### Browser Integration Tests (~10%)

**Purpose**: Test UI rendering and interaction behavior with **mocked backend responses**.

**What These Tests Validate**:
- Page rendering (cards, lists, modals)
- User interactions (clicks, form inputs, navigation)
- Loading/empty/error states
- Client-side state management
- UI feedback (toasts, button states)

**What These Tests Do NOT Validate**:
- ❌ Real backend API behavior
- ❌ Real database persistence
- ❌ Real external APIs (Steam, IGDB, HLTB)
- ❌ Real authentication flow

**Test Files** (`frontend/tests/e2e/`):
- `recommendations.spec.ts` — Recommendation card rendering, match %, HLTB times, IGDB scores
- `feedback-persistence.spec.ts` — Like/Dislike/Dismiss UI behavior with mocked persistence
- `library.spec.ts` — Library page rendering and filtering
- `catalog.spec.ts`, `stats.spec.ts`, `insights.spec.ts`, `chat.spec.ts`, `settings.spec.ts`

**Mocking Strategy**:
- Mock API routes are registered via `tests/e2e/helpers/mock-api.ts`
- API responses return deterministic test fixtures
- Feedback state is stored in an in-memory `Map` (`sharedFeedbackStore`)
- When the page refreshes, the mock API returns the stored state
- This proves the **frontend** correctly loads and displays persisted feedback

**Why Mocked?**
- ✅ Fast (~20 seconds for full suite)
- ✅ Reliable (no network flakiness or rate limits)
- ✅ Isolated (no dependency on real user data or external APIs)
- ✅ Repeatable (same test data every time)
- ✅ Privacy (never uses personal Steam account data)

**Important**: These are **NOT true end-to-end tests**. They are browser integration tests with mocked backends.

---

### True End-to-End Tests (~5%)

**Purpose**: Validate critical user journeys through the **real deployed application services and real persistence layer**.

**What These Tests Validate**:
- ✅ Real frontend (Next.js)
- ✅ Real backend API (FastAPI)
- ✅ Real persistence layer (PostgreSQL)
- ✅ Production-like authentication
- ✅ Real data flow across system boundaries

**Current Status**: Implemented in `frontend/tests/browser/e2e/`. Requires `E2E_ENABLED=1`, dedicated test database, and seeded data.

**Test Files**:
- `auth.e2e.spec.ts` — Unauthenticated redirect, login page
- `feedback-persistence.e2e.spec.ts` — Like/dislike/dismiss feedback persists across reloads (real PostgreSQL)
- `recommendation-generation.e2e.spec.ts` — User triggers refresh, recommendations load from real backend
- `library-sync.spec.ts` — Library display, status persistence, recommendations, feedback (full flow)

**Principles**:
- Test only the most critical business flows
- Avoid broad duplication with mocked browser tests
- **Provision test state automatically** (never require manual setup)
- Prefer dedicated test users, seeded data, or setup APIs
- Reuse authenticated browser state (Playwright storage state) instead of logging in on every test
- **Run against a dedicated test environment** — never rely on personal accounts or unmanaged shared state

**What Is NOT Acceptable**:
- ❌ Tests that depend on manual login before running
- ❌ Tests that require clicking through onboarding first
- ❌ Tests that rely on pre-existing data with unknown state
- ❌ Tests that simulate persistence using in-memory mocks while claiming to validate real persistence

**If backend persistence is mocked, the test is NOT true E2E.** It belongs in the browser integration layer.

---

### Accessibility Tests

**Purpose**: Automate key WCAG 2.1 AA checks and catch common accessibility regressions.

**Test File**: `frontend/tests/e2e/accessibility.spec.ts`

**What Is Tested**:
- Automated accessibility audits on key pages
- Interactive elements have accessible names
- Status tabs use `role="tablist"` + `aria-selected`
- Keyboard navigation (Tab → Enter → Escape)
- Detectable contrast issues and other automated checks

**Run**: `npm run test:a11y`

> **Note**: Automated tools catch many issues but do not guarantee full WCAG 2.1 AA compliance. Manual review is still necessary for complete accessibility validation.

---

### Smoke Tests

**Purpose**: Confirm the application starts and core routes are reachable.

**Test File**: `frontend/tests/e2e/health.spec.ts`

**Principles**:
- Keep minimal
- Validate environment is usable
- Do not overload with deep business assertions

---

## Classification Rules

To keep the suite honest and maintainable, each test must fit exactly one category.

### A test is a **Unit Test** when:
- ✅ It tests a single function, component, or module
- ✅ All dependencies are mocked or stubbed
- ✅ It runs in milliseconds

### A test is an **API Integration Test** when:
- ✅ It tests an HTTP endpoint
- ✅ It uses an in-memory database or mocked external APIs
- ✅ It validates request/response contracts

### A test is a **Browser Integration Test** when:
- ✅ The frontend runs in a browser
- ✅ API requests are mocked or stubbed
- ✅ The backend/database is NOT the source of truth
- ✅ It validates UI behavior, rendering, or interaction states

### A test is a **True End-to-End Test** when:
- ✅ The browser drives the real frontend
- ✅ The frontend talks to the real backend API
- ✅ The backend uses the real persistence layer (PostgreSQL)
- ✅ It validates a real user flow across deployed application services

**This distinction matters** because mislabeling mocked tests as E2E creates false confidence and makes coverage reports misleading.

---

## Directory Layout

### Current Structure

```
frontend/tests/
├── unit/
│   ├── components/     # React Testing Library component tests
│   └── lib/            # api.ts, statuses.ts utility tests
├── integration/
│   └── api-routes/     # Next.js proxy, auth callback, session handler
└── browser/            # Playwright browser tests
    ├── integration/    # Browser integration tests (mocked backend)
    ├── accessibility/  # WCAG 2.1 AA compliance tests
    ├── smoke/          # Quick health checks (auth, health endpoints)
    ├── helpers/        # mock-api.ts, global-setup.ts
    └── features/       # Gherkin .feature files (optional)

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

> **Note**: The `frontend/tests/e2e/` directory name is semantically awkward — it currently contains browser integration tests with mocked backends, not true E2E tests. This will be reorganized in the future.

### True E2E Tests

True E2E tests are now available in `tests/browser/e2e/`:

```
frontend/tests/browser/
├── integration/    # ✅ Mocked backend tests
├── e2e/            # ✅ True E2E tests (real backend, real database)
│   ├── library-sync.spec.ts
│   └── README.md   # Setup instructions
├── accessibility/  # ✅ WCAG audits
├── smoke/          # ✅ Health checks
└── helpers/        # ✅ Shared utilities
```

**Prerequisites:**
- Dedicated test database (`TEST_DATABASE_URL`)
- Seeded test data (`python -m tests.fixtures.seed_test_data seed`)
- Backend running against test database
- `E2E_ENABLED=1` environment variable

**Running:**
```bash
E2E_ENABLED=1 npm run test:e2e tests/browser/e2e/
```

True E2E tests are **skipped by default** because they require infrastructure setup. See `frontend/tests/browser/e2e/README.md` for complete setup instructions.

---

## Running Tests

### Frontend

**Required env:** `BASE_URL` must be set for unit, integration, and E2E tests (no fallback). Add `BASE_URL=http://localhost:3000` to `.env` or set it in CI.

```bash
cd frontend

npm test                  # unit + integration (single run)
npm run test:watch        # watch mode — re-runs on save (TDD inner loop)
npm run test:coverage     # with coverage report (must hit 80% gates)
npm run test:e2e          # Browser integration tests (mocked backend)
npm run test:e2e:headed   # With browser visible
npm run test:e2e:ui       # Playwright UI mode (interactive)
npm run test:a11y         # Accessibility scans only
npm run test:new MyComponent  # Scaffold a failing test file (TDD red phase)
```

> **Note:** Playwright can be configured to start the dev server automatically via `webServer` in `playwright.config.ts`. This is the recommended pattern to avoid manual server management.

### Backend

```bash
cd backend
source .venv/bin/activate

python -m pytest tests/                          # Full suite
python -m pytest tests/unit/                     # Unit tests only
python -m pytest tests/integration/             # Integration tests only
python -m pytest tests/ --cov=. --cov-report=term-missing  # With coverage
python -m pytest tests/ -x                      # Stop on first failure
python -m pytest tests/ -k "library"            # Filter by name
```

**No running database required** — tests use an **in-memory SQLite** database with `StaticPool`.

---

## Coverage Thresholds

```
Frontend (Vitest / v8): lines 80%, functions 80%, branches 75%, statements 80%
Backend (pytest-cov): lines 80% (fail_under = 80)
```

Coverage is reported for `components/`, `lib/`, `app/api/`, and `middleware.ts` on the frontend. `components/ui/` and `PerformancePanel.tsx` are excluded.

---

## Testing Tools

| Layer | Frontend | Backend |
|-------|----------|---------|
| Unit runner | Vitest | pytest |
| Component tests | @testing-library/react | — |
| API mocking | msw (Mock Service Worker) | respx |
| Browser tests | Playwright | — |
| BDD / Gherkin | feature files + Playwright | pytest-bdd |
| Accessibility | @axe-core/playwright | — |
| Coverage | v8 (via Vitest) | pytest-cov |

---

## Test Design Standards

### Use Resilient Selectors

**Prefer**:
- Accessible roles (`getByRole`)
- Visible labels (`getByLabel`)
- Stable test IDs (`data-testid`)
- Explicit user-facing contracts

**Avoid**: Brittle selectors based on styling, DOM structure, or arbitrary nesting.

Playwright recommends user-facing locators because they are more resilient to UI refactors.

### Avoid Arbitrary Waits

**Do NOT** use fixed sleeps to "stabilize" tests.

**Prefer**:
- Built-in waiting behavior (`waitForSelector`, `waitForLoadState`)
- Explicit assertions (`expect().toBeVisible()`)
- Event-driven synchronization
- Network or UI state completion checks

Auto-waiting and retry behavior are core parts of modern browser test frameworks.

### Keep Tests Isolated

Each test must be independently runnable and must not depend on execution order or leftover state.

Use `test.beforeEach()` to reset state, not `test.beforeAll()` for shared mutable state.

### Assert Behavior, Not Implementation

Tests should verify what the user can observe:
- Visible content
- Enabled or disabled actions
- Persistence after reload
- Correct routing
- Correct feedback state

Avoid asserting internal implementation details unless there is no meaningful user-facing equivalent.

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

**Full validation is manual:** In the repo go to **Actions** → **Test Suite (Full)** → **Run workflow**. That runs browser integration tests (Playwright), accessibility (axe), Docker build, and npm/pip audit.

Local **pre-push** still runs the full gate (lint, unit, backend, browser integration, a11y) so you don't open PRs that would fail a full run.

> **Note**: This is a temporary tradeoff. The long-term goal is automated scheduled or merge-gated full validation in CI, so the remote system of record enforces the full standard without relying solely on local pre-push hooks.

---

## Authentication Strategy

### For Browser Integration Tests (Mocked)
Mock the session endpoint to return a test user. No real authentication required.

### For True E2E Tests (Future)
- Keep 1-2 tests that validate the real authentication flow
- For the rest, reuse stored authenticated state (Playwright storage state) to avoid repeated login steps

```typescript
// Save auth state once
await page.context().storageState({ path: 'auth.json' })

// Reuse in other tests
const context = await browser.newContext({ storageState: 'auth.json' })
```

---

## Test Data Strategy

### Unit Tests
- Use inline fixtures or factory functions
- No database, no network

### API Integration Tests
- Use in-memory SQLite (backend) or mocked fetch (frontend)
- Deterministic test data

### Browser Integration Tests
- Use mocked API responses via `tests/e2e/helpers/mock-api.ts`
- Deterministic test fixtures
- In-memory state for simulated persistence

### True E2E Tests (Future)
- Use dedicated test users (not personal accounts)
- Seed required data automatically (Alembic fixtures, API setup, or test-only endpoints)
- Reset state between runs

**Manual test preparation is NOT acceptable for CI-grade testing.** State must be provisioned automatically.

---

## Writing Tests

### Frontend Component Tests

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

```python
from httpx import AsyncClient
from main import app

async def test_get_library(client: AsyncClient):
    response = await client.get("/api/library/76561198000000001")
    assert response.status_code == 200
    assert isinstance(response.json(), list)
```

### Browser Integration Tests

```typescript
import { test, expect } from "@playwright/test"
import { mockApiRoutes } from "./helpers/mock-api"

test("user can like a recommendation", async ({ page }) => {
  await mockApiRoutes(page) // Mock backend
  await page.goto("/recommendations")
  
  const likeButton = page.getByRole("button", { name: "Like" }).first()
  await likeButton.click()
  
  // Assert accessible state or visible feedback, not CSS classes
  await expect(likeButton).toHaveAttribute("aria-pressed", "true")
  // Or: await expect(page.getByText("Liked!")).toBeVisible()
})
```

---

## Test Best Practices

1. **Test behavior, not implementation** — verify what the user sees/experiences, not internal state
2. **Arrange-Act-Assert** — set up data, perform action, verify result
3. **One behavior per test when practical** — use as many assertions as needed to validate that behavior clearly
4. **Use descriptive test names** — `it("shows error when API fails")` not `it("test 1")`
5. **Mock external dependencies** — don't call real Steam/IGDB APIs in tests
6. **Keep tests fast** — unit tests in milliseconds, full suite in seconds
7. **Don't test framework code** — trust that React/FastAPI work, test your logic
8. **Be honest about test scope** — don't call mocked tests "E2E"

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

### Browser Tests

```bash
# Run with browser visible
npm run test:e2e:headed

# Interactive UI mode
npm run test:e2e:ui

# Run a single spec
npx playwright test tests/e2e/library.spec.ts
```

---

## Current State Assessment

### What Is Good ✅
- Strong unit test coverage (~60% of suite)
- Fast, reliable browser integration tests with mocked backends
- Accessibility testing integrated
- TDD workflow with pre-commit hooks
- In-memory SQLite for fast backend tests

### What Needs Improvement ⚠️

1. **No True E2E Tests**: We currently have **zero** tests that validate real persistence through the real backend and database.

2. **Test Taxonomy**: Some browser integration tests were previously mislabeled as "E2E" or "integration tests" when they use mocked backends.

3. **BDD Coverage**: Gherkin feature files exist but are not fully implemented.

### Immediate Next Steps

1. ✅ **Clarify test taxonomy**: Browser tests with mocked backends are "browser integration tests," not "E2E"
2. ⏳ **Add true E2E tests**: Implement 2-3 critical tests that hit real backend + real PostgreSQL
3. ⏳ **Add test data seeding**: Create Alembic fixtures or API helpers for E2E tests
4. ⏳ **Implement BDD scenarios**: Wire up existing Gherkin files to Playwright/pytest

---

## Advanced Test Patterns

### Shared Test Fixtures

**Location**: `frontend/tests/fixtures/factories.ts`

Use factory functions to create test data consistently:

```typescript
import { makeUserGame, makeRecommendation, makeDiscoverItem } from "../../fixtures/factories"

// Create test data with defaults
const game = makeUserGame()

// Override specific fields
const playingGame = makeUserGame({ status: "playing", playtime_minutes: 600 })
```

**Benefits**:
- Reduces duplication across tests
- Centralizes test data structure
- Makes tests more maintainable

### Global Mock Setup

**Location**: `frontend/vitest.setup.ts`

Common mocks are configured globally:
- `next/image` - Returns React elements
- `next/navigation` - Provides router mocks
- `framer-motion` - Simplified animations
- `sonner` - Toast notifications
- UI components (`Button`, `Dialog`, `Tabs`, etc.)
- MSW server for API mocking

**Only mock locally** when you need test-specific behavior.

### Property-Based Testing

**Location**: `backend/tests/unit/recommender/test_content_model_properties.py`

Use `hypothesis` to test mathematical properties:

```python
from hypothesis import given, strategies as st

@given(
    scores=st.lists(st.floats(min_value=0.0, max_value=1.0), min_size=1, max_size=100),
)
def test_scores_are_bounded(scores):
    """All similarity scores should be between 0 and 1."""
    for score in scores:
        assert 0.0 <= score <= 1.0
```

**When to use**:
- Testing mathematical invariants
- Verifying algorithm properties (symmetry, transitivity, bounds)
- Finding edge cases automatically

### Error Boundary Testing

**Location**: `frontend/tests/unit/components/ErrorBoundary.test.tsx`

Test error recovery and graceful degradation:

```typescript
it("catches errors and displays fallback UI", () => {
  render(
    <ErrorBoundary fallback={<div>Something went wrong</div>}>
      <ComponentThatThrows />
    </ErrorBoundary>
  )
  
  expect(screen.getByText("Something went wrong")).toBeInTheDocument()
})
```

**Test scenarios**:
- Component crashes
- Null/undefined props
- Empty arrays
- API failures
- Network timeouts

### Race Condition Testing

**Location**: `frontend/tests/unit/lib/race-conditions.test.ts`

Test concurrent operations and async edge cases:

```typescript
it("cancels stale requests using AbortController", async () => {
  const controller1 = new AbortController()
  const controller2 = new AbortController()
  
  const promise1 = fetchData(controller1.signal)
  const promise2 = fetchData(controller2.signal)
  
  controller1.abort() // Cancel stale request
  
  await expect(promise1).rejects.toThrow("Aborted")
  await expect(promise2).resolves.toBeDefined()
})
```

**Test scenarios**:
- Concurrent API calls (last call wins)
- Request cancellation
- Debouncing/throttling
- Promise races
- Stale closures
- Cleanup on unmount

### Semantic Assertions

**Always prefer semantic queries over CSS selectors**:

```typescript
// ✅ GOOD - Tests behavior
expect(screen.getByRole("button", { name: /submit/i })).toBeInTheDocument()
expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Title")

// ❌ BAD - Tests implementation
expect(document.querySelector(".btn-primary")).toBeInTheDocument()
expect(screen.getByText("Title")).toHaveClass("text-xl font-bold")
```

### Proper Waiting Patterns

**Replace arbitrary waits with condition-based waiting**:

```typescript
// ✅ GOOD - Wait for specific condition
await waitFor(() => {
  expect(screen.getByRole("button")).toHaveAttribute("aria-pressed", "true")
})

// ❌ BAD - Arbitrary timeout
await page.waitForTimeout(1000)
```

### Test Organization

**Group related tests with describe blocks**:

```typescript
describe("GameCard", () => {
  describe("Rendering", () => {
    it("displays game name")
    it("shows playtime")
  })
  
  describe("Interactions", () => {
    it("calls onClick when clicked")
    it("toggles favorite state")
  })
  
  describe("Accessibility", () => {
    it("has proper ARIA labels")
    it("supports keyboard navigation")
  })
})
```

### Backend Test Isolation

**Each test gets a fresh database**:

```python
@pytest.fixture
def db():
    """Provides a fresh database session for each test."""
    # Automatically rolls back after test
    session = TestSessionLocal()
    try:
        yield session
    finally:
        session.rollback()
        session.close()
```

**Use factories for test data**:

```python
def make_user(db, steam_id="76561198000000001", **overrides):
    user = User(steam_id=steam_id, **overrides)
    db.add(user)
    db.commit()
    db.refresh(user)
    return user
```

---

## Test Quality Checklist

Before marking a test complete, verify:

- [ ] Tests behavior, not implementation details
- [ ] Uses semantic queries (getByRole, getByLabel)
- [ ] No arbitrary waits (use waitFor with conditions)
- [ ] Proper cleanup (mocks reset, timers cleared)
- [ ] Descriptive test names (what + expected outcome)
- [ ] Tests edge cases (null, empty, error states)
- [ ] No test interdependencies (can run in any order)
- [ ] Fast execution (< 100ms for unit, < 1s for integration)

---

## Further Reading

- [Development Guide](development.md) — Local setup and workflows
- [Architecture Overview](architecture.md) — System design
- [Project Structure](project-structure.md) — File organization
