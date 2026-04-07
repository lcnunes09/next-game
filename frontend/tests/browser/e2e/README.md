# True End-to-End Tests

This directory contains **true E2E tests** that run against the full application stack with real services and real persistence.

## What Makes These "True E2E"?

These tests verify complete user journeys across real system boundaries:

- ✅ Real browser (Playwright)
- ✅ Real Next.js frontend
- ✅ Real FastAPI backend
- ✅ Real PostgreSQL database
- ✅ Real persistence across page reloads
- ✅ No mocked API responses
- ✅ No in-memory state

## Prerequisites

### 1. Dedicated Test Database

True E2E tests require a **dedicated test database** that is completely separate from development and production:

```bash
# Create test database (PostgreSQL)
createdb nextgame_test

# Set environment variable
export TEST_DATABASE_URL="postgresql://user:pass@localhost:5432/nextgame_test"
```

**Safety Check:** The seeding script will refuse to run unless `TEST_DATABASE_URL` contains the word "test" in the connection string.

### 2. Seed Test Data

Before running E2E tests, seed the test database with known, predictable data:

```bash
cd backend
source .venv/bin/activate
python -m tests.fixtures.seed_test_data seed
```

This creates:
- A test user (Steam ID: `76561198000000000`)
- 3 library games (Dota 2, Cyberpunk 2077, Elden Ring)
- 2 recommendations (The Witcher 3, Red Dead Redemption 2)

### 3. Run Backend Against Test Database

Start the backend pointing to the test database:

```bash
cd backend
export DATABASE_URL=$TEST_DATABASE_URL
uvicorn main:app --reload --port 8000
```

### 4. Run Frontend

Start the frontend in a separate terminal:

```bash
cd frontend
npm run dev
```

## E2E Spec Files

| File | Purpose |
|------|---------|
| `library-sync.spec.ts` | Library display, status persistence, recommendations, feedback |
| `auth.e2e.spec.ts` | Login redirect, Steam sign-in page |
| `recommendation-generation.e2e.spec.ts` | Refresh/generate recommendations against real backend |
| `feedback-persistence.e2e.spec.ts` | Like/dislike/dismiss feedback persists across reloads |

## Running True E2E Tests

True E2E tests are **skipped by default** because they require infrastructure setup. To run them:

```bash
cd frontend
E2E_ENABLED=1 npm run test:e2e tests/browser/e2e/
```

Or run a specific test file:

```bash
E2E_ENABLED=1 npx playwright test tests/browser/e2e/library-sync.spec.ts
E2E_ENABLED=1 npx playwright test tests/browser/e2e/auth.e2e.spec.ts
E2E_ENABLED=1 npx playwright test tests/browser/e2e/recommendation-generation.e2e.spec.ts
E2E_ENABLED=1 npx playwright test tests/browser/e2e/feedback-persistence.e2e.spec.ts
```

## Test Data Management

### Reseed Data

If test data becomes corrupted or you need a fresh start:

```bash
cd backend
python -m tests.fixtures.seed_test_data clean
python -m tests.fixtures.seed_test_data seed
```

### Clean Data

To remove all test data:

```bash
cd backend
python -m tests.fixtures.seed_test_data clean
```

## CI Integration

To run true E2E tests in CI, you need:

1. **Dedicated test database** provisioned by CI (e.g., PostgreSQL service container)
2. **Data seeding step** before tests run
3. **Backend and frontend** started in background
4. **E2E_ENABLED=1** environment variable set

Example GitHub Actions workflow:

```yaml
e2e-tests:
  runs-on: ubuntu-latest
  services:
    postgres:
      image: postgres:16
      env:
        POSTGRES_DB: nextgame_test
        POSTGRES_PASSWORD: test
      options: >-
        --health-cmd pg_isready
        --health-interval 10s
        --health-timeout 5s
        --health-retries 5

  steps:
    - uses: actions/checkout@v4
    
    - name: Seed test data
      run: |
        cd backend
        pip install -r requirements.txt
        export TEST_DATABASE_URL="postgresql://postgres:test@localhost:5432/nextgame_test"
        python -m tests.fixtures.seed_test_data seed
    
    - name: Start backend
      run: |
        cd backend
        export DATABASE_URL=$TEST_DATABASE_URL
        uvicorn main:app --port 8000 &
    
    - name: Start frontend
      run: |
        cd frontend
        npm install
        npm run dev &
    
    - name: Run E2E tests
      run: |
        cd frontend
        E2E_ENABLED=1 npx playwright test tests/browser/e2e/
```

## Writing New True E2E Tests

When adding new true E2E tests:

1. **Always check `E2E_ENABLED`** and skip if not set:
   ```typescript
   test.skip(!E2E_ENABLED, "True E2E tests require E2E_ENABLED=1")
   ```

2. **Use seeded test data** - don't rely on dynamic data generation

3. **Test real persistence** - verify data survives page reloads

4. **Test complete flows** - not just individual actions

5. **Add descriptive comments** explaining what real system boundaries are being crossed

## Comparison: Browser Integration vs True E2E

| Aspect | Browser Integration (`tests/browser/integration/`) | True E2E (`tests/browser/e2e/`) |
|--------|---------------------------------------------------|--------------------------------|
| Backend | Mocked (mock-api.ts) | Real FastAPI |
| Database | None | Real PostgreSQL |
| Persistence | In-memory Map | Real database |
| Speed | Fast (~5s per test) | Slower (~15s per test) |
| Setup | None | Requires test DB + seeding |
| CI | Runs on every PR | Manual trigger or nightly |
| Purpose | Fast feedback on UI behavior | Verify full stack integration |

## Troubleshooting

### Tests fail with "connection refused"

- Ensure backend is running on port 8000
- Ensure frontend is running on port 3000
- Check `BACKEND_URL` in `.env`

### Tests fail with "no recommendations found"

- Reseed test data: `python -m tests.fixtures.seed_test_data seed`
- Verify test database is being used (check `TEST_DATABASE_URL`)

### Tests are skipped

- Set `E2E_ENABLED=1` environment variable
- Verify test database is set up and seeded

### Data persists between test runs

This is expected! True E2E tests use a real database. If you need a clean slate:

```bash
python -m tests.fixtures.seed_test_data clean
python -m tests.fixtures.seed_test_data seed
```

## Future Improvements

- [ ] Automated test environment provisioning (Docker Compose)
- [ ] Test user account management (create/cleanup)
- [ ] Parallel test execution with isolated databases
- [ ] Visual regression testing (Percy, Chromatic)
- [ ] Performance monitoring (Lighthouse CI)
