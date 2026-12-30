# AGENTS.md — NextGame

> Context and instructions for AI coding agents working on this project.

---

## What this project is

**NextGame** is a single-user personal gaming companion that connects to one Steam account, enriches every owned game with IGDB and HowLongToBeat metadata, and runs a local ML + LLM pipeline to surface backlog recommendations and power an AI gaming assistant.

It is **not** a multi-user platform. All recommendation logic, AI personalization, and stats are scoped to the single Steam account configured in `.env`.

---

## Tech stack

| Layer | Technology |
|---|---|
| Frontend | Next.js 15 (App Router), React 19, TypeScript, Tailwind CSS |
| Backend | FastAPI (Python 3.12), SQLAlchemy 2, Alembic, Pydantic v2 |
| Database | PostgreSQL 16 |
| Cache / Queue | Redis 7, Celery 5 + Celery Beat |
| LLM | Ollama (`openhermes` default, `mistral:7b` fallback) |
| Embeddings | `sentence-transformers` — `all-MiniLM-L6-v2` (384-dim) |
| Recommender | scikit-learn TF-IDF + cosine similarity; `implicit` ALS (unused in prod) |
| UI components | Radix UI primitives, Framer Motion, `@tanstack/react-virtual` |
| Auth | Steam OpenID → JWT stored in `ng_session` cookie (signed with `AUTH_SECRET`) |

---

## Monorepo structure

```
next-game/
├── frontend/          # Next.js 15 App Router
├── backend/           # FastAPI application
├── llm-training/      # Optional LoRA fine-tuning scripts (not part of the app)
├── docker-compose.yml # Canonical way to run everything
├── .env               # Single env file for all services (never commit)
└── .env.example       # Template
```

---

## Spec-driven development

This project uses **spec-anchored development**: a spec document is written (or updated) before any non-trivial implementation begins, and it stays alive as the feature evolves. Specs are the source of truth for *what* to build and *why*; tests are the source of truth for *whether* it works.

### Where specs live

```
specs/
├── TEMPLATE.md          # Copy this when starting a new spec
├── recommendations.md   # Example of a completed spec
└── <feature>.md         # One file per feature/domain
```

### When to write a spec

Write or update a spec before touching code when the change:
- Introduces a new user-facing feature
- Modifies the ML/AI pipeline (recommender, RAG, embeddings, prompts)
- Adds or changes a database table or migration
- Touches the authentication or proxy layer
- Requires coordinated changes across frontend and backend

A spec is **not** required for: bug fixes with an obvious cause, style/copy changes, adding a test for existing behaviour, dependency bumps, or CI/tooling config changes.

### Spec lifecycle

```
draft → review → approved → in-progress → done
                                ↑               ↓
                             evolving  ←────────┘
```

- **draft**: being written, not ready for implementation
- **review**: complete enough to be read and challenged — pause coding and get this right
- **approved**: implementation can start; the spec is the implementation contract
- **in-progress**: actively being built; update the spec if anything changes during implementation
- **done**: feature is shipped; spec stays in the repo as documentation
- **evolving**: feature is revisited; spec is updated before code is changed

### What a spec contains

Use `specs/TEMPLATE.md` as the starting point. Every spec must have:

1. **Problem / motivation** — what gap does this solve, concretely?
2. **Requirements** — must-have, nice-to-have, and explicit out-of-scope items
3. **Architectural considerations** — key design decisions as a decision table (options, chosen, reason)
4. **Implementation plan** — broken into small, independently-testable phases (each phase = one PR)
5. **Open questions** — things that need an answer before or during implementation
6. **Change log** — date-stamped record of every significant revision

### How specs integrate with TDD

The spec defines **what** phases to implement and what the test plan for each phase is. TDD defines **how** to verify each phase. The flow is:

```
Write spec (phases + test plan)
    ↓
Phase 1: write failing tests (RED) → implement → green → coverage gate → PR
    ↓
Phase 2: write failing tests (RED) → implement → green → coverage gate → PR
    ↓
...
    ↓
Mark spec status: done (or evolving)
```

Each phase in the spec maps to one focused PR. Never mix phases in a single PR.

### Rules for agents

- **Never start a non-trivial implementation without a spec**. If a spec doesn't exist, create it first and let it settle before writing code.
- **Keep the spec updated**. If you course-correct during implementation (different approach, changed scope), update the spec immediately — not at the end.
- **Reference the spec in your PR description**. Link to `specs/<feature>.md` so reviewers have context.
- **Update the change log** in the spec whenever the spec itself changes.
- **Do not gold-plate**. If something is in the nice-to-have section or out of scope, leave it there unless the spec is explicitly revised.

---

## Agent workflow

### Before writing any code

1. **Spec check (mandatory).** Before touching any file, explicitly state whether a spec is needed:
   - Look in `specs/` for an existing spec that covers this work.
   - If one exists, reference it and confirm its status.
   - If none exists, evaluate against the criteria below.
   - **Say your conclusion out loud** — e.g. "No spec needed: this is a config/dependency change" or "This needs a spec: it adds a new user-facing feature. Creating one now."
   - A spec is **not** required for: bug fixes with an obvious cause, style/copy changes, adding a test for existing behaviour, dependency bumps, or CI/tooling config changes.
   - A spec **is** required when the change: introduces a new user-facing feature, modifies the ML/AI pipeline, adds or changes a database table/migration, touches auth or the proxy layer, or requires coordinated changes across frontend and backend.
   - **If in doubt, write the spec.** The cost of an unnecessary spec is low; the cost of building the wrong thing is high.
2. Read the relevant existing files — don't guess at conventions.
3. Run the test suite for the area you're touching to establish a green baseline.
4. For any non-trivial change, write or update the test first (red → green → refactor).

### After making changes

Always run the quality gates for whatever layer you touched before considering the task done:

```bash
# Frontend — after any change to components/, lib/, app/api/, or proxy.ts
cd frontend
npm run lint          # ESLint + TypeScript check
npm test              # unit + integration suite (must stay green)
npm run test:coverage # confirm you haven't dropped below the 80% gate

# Backend — after any change to api/, models.py, schemas.py, recommender/, services/, llm/
cd backend
source .venv/bin/activate
python -m pytest tests/ -x        # stop on first failure
python -m pytest tests/ --cov=. --cov-report=term-missing  # confirm 80% gate
```

If either suite was green before your change and is red after, **fix it before moving on**.

### Running a single test

```bash
# Frontend — run tests matching a name pattern
cd frontend && npx vitest run -t "GameCard"

# Frontend — run a specific test file
cd frontend && npx vitest run tests/unit/components/GameCard.test.tsx

# Backend — run tests matching a name pattern
cd backend && python -m pytest tests/ -k "test_library"

# Backend — run a specific test file
cd backend && python -m pytest tests/unit/recommender/test_content_model.py
```

### TDD workflow (new feature or bug fix)

```bash
# 1. Scaffold a failing frontend test (RED)
cd frontend && npm run test:new MyComponent

# 2. Watch mode — see it fail, implement, see it pass (GREEN)
cd frontend && npm run test:watch

# 3. Coverage gate — confirm you haven't dropped below 80%
cd frontend && npm run test:coverage
```

### E2E tests

E2E and accessibility tests start their own app on port `3100` with throwaway secrets (no `.env`, no running server needed):

```bash
cd frontend
npm run test:e2e          # Playwright — all E2E specs
npm run test:e2e:headed   # with browser visible (good for debugging)
npm run test:e2e:ui       # Playwright interactive UI
npm run test:a11y         # axe-core WCAG 2.1 AA scans only
npm run playwright:report  # open last HTML report (repo root: ./playwright-report)
```

To run a **narrow subset while debugging** (do not add a package.json script per pattern — use the CLI):

```bash
cd frontend && CI= npx playwright test tests/e2e/accessibility.spec.ts --grep "Tab key reaches"
```

From the **repo root** (workspace-aware):

```bash
npm run test:frontend:playwright        # all Playwright E2E — same as npm run test:e2e
npm run test:frontend:playwright:report # show-report (./playwright-report at repo root; same as `npx playwright show-report` from root)
```

---

## Commit guidelines

### Commit often, commit small

The single most important commit rule: **commit every logical unit of work as soon as it is green.** Do not batch multiple unrelated changes into one commit, and never let a full feature accumulate as one giant commit at the end. A good commit represents one thing that could be reverted without affecting anything else.

Practical triggers for a commit:
- A new test is written and passes
- A schema change + migration is complete and tested
- A single endpoint is added and its integration test passes
- A component is built and its unit tests pass
- A refactor is complete and all existing tests still pass
- A spec file is created or significantly updated

### Pre-commit checklist

The Husky `pre-commit` hook runs **lint-staged**:

- **Frontend** (when `frontend/**/*.{ts,tsx}` is staged): `npm run lint` then `vitest run --changed`
- **Backend** (when `backend/**/*.py` is staged): `pytest tests/ -x -q`

Run the quality gate for the layer you changed before committing; the hook will run the above automatically. **Never use `--no-verify` or `HUSKY=0`** on commit or push — fix failing hooks instead.

### Pre-push gate (full CI parity)

The Husky `pre-push` hook runs the same checks as CI so PRs don't fail after open:

1. **Frontend lint** — ESLint + type check  
2. **Frontend unit + integration** — Vitest with coverage  
3. **Backend tests** — pytest with coverage  
4. **E2E** — Playwright (Chromium)  
5. **Accessibility** — axe WCAG 2.1 AA  

**E2E and a11y start their own app** on port `3100` with a per-run random `AUTH_SECRET`; nothing needs to be running first and no secret is read. If the hook fails on E2E or a11y with a connection error, check that port `3100` is free. **Never use `--no-verify` or `HUSKY=0`** to skip the hook — fix failing hooks or tests instead.

You can run the full gate manually: `npm run pre-push`.

### GitHub Actions (CI)

To keep Actions usage low (free-tier friendly), **automatic CI runs only fast checks** on every pull request to `main`:

- **Test Suite (Fast)** — Frontend lint, frontend unit+integration (Vitest), backend unit+integration (pytest). No E2E, no Docker, no audit.

**Full validation is manual:** In the repo go to **Actions** → **Test Suite (Full)** → **Run workflow**. That runs E2E (Playwright), accessibility (axe), Docker build, and npm/pip audit. Run it when you want full confidence (e.g. before release or when fixing a tricky PR).

Local **pre-push** still runs the full gate (lint, unit, backend, E2E, a11y) so you don’t open PRs that would fail a full run; CI just doesn’t run the heavy jobs on every push.

### Commit message format

Use conventional commits with a scope (enforced by the `commit-msg` hook, which runs `scripts/check-commit-msg.sh`):

```
<type>(<scope>): <short description>
```

| Type | Use when |
|---|---|
| `feat` | adding new behaviour |
| `fix` | correcting a bug |
| `test` | adding or updating tests only |
| `refactor` | restructuring code without changing behaviour |
| `docs` | spec files, AGENTS.md, README, comments |
| `chore` | deps, config, migrations, tooling |

```bash
# Good examples
git commit -m "feat(library): add sort-by-last-played option"
git commit -m "test(recommendations): add integration test for explanation caching"
git commit -m "fix(rag): handle missing embeddings gracefully in retrieval"
git commit -m "chore(db): add migration 0007 for game notes field"
git commit -m "docs(specs): add spec for chat session persistence"
git commit -m "refactor(hybrid): extract seed selection into its own function"

# Bad examples — too vague, too large, or batching unrelated things
git commit -m "wip"
git commit -m "various fixes"
git commit -m "finished the feature"
```

---

## PR and review workflow

### One phase = one PR

Each PR must correspond to **one phase** from a spec. Never bundle multiple spec phases into a single PR. Small PRs are reviewed faster, are easier to revert, and make the git history useful.

### Before opening a PR

**Everything must pass locally before you submit or update a PR.** Do not push with `--no-verify` or `HUSKY=0`; fix any failing hook or test instead.

1. Run the full gate: push your branch and the **pre-push** hook runs lint, unit, backend, E2E, and a11y. Or run `npm run pre-push` yourself first and fix any failure before pushing.
   **Agents push feature branches only**, after the gate passes (see `specs/agent-push-workflow.md` Phase 3). The permission allows `git push [-u] origin feat|fix|docs|chore|claude/<name>` and `gh pr create`. It denies force pushes, deleting refs, anything naming `main`/`master` (substring match, so avoid those words in branch names), `--no-verify`, `HUSKY=…`, hook-path changes, `gh pr merge`/`review`, branch-protection changes, and edits to `.husky/`, `scripts/pre-push-gate.sh` and `.claude/settings*.json`. These rules are a guardrail; the boundary is GitHub branch protection on `main` (owner setup: `docs/development.md` → "Branch protection"). Agents never merge or approve.
2. Check that coverage has not dropped below the 80% gate.
3. Confirm the spec status is updated (`in-progress` → `done` for the completed phase, or `evolving` if the spec changed during implementation).
4. Verify the commit history for the branch is clean — no "wip", "fix", or "temp" commits. Squash if needed.

### Get explicit sign-off before moving on

- **Dependent tasks or phases** (where task N+1 builds on task N's schema, migration, or API): do not start until the current PR is merged (or explicitly approved to stack).
- **Independent tasks** (disjoint files/areas, e.g., CLI vs. frontend vs. backend bug fix): may proceed in parallel as separate PRs each branched cleanly off `main` when the user requests or approves batching work. Never stack unrelated PRs on top of each other.

After pushing a PR:

1. Summarise what was built and how to verify it works (what to click, what to run).
2. Ask the user to confirm everything looks correct (when waiting for review before a dependent step).
3. Wait for the user's go-ahead before opening a dependent phase or PR.

This prevents a chain of dependent, unreviewed PRs that are hard to untangle while letting independent work move in parallel.

### PR title and body format

GitHub loads `.github/PULL_REQUEST_TEMPLATE.md` when you open a PR — **always fill it in** (summary, verify steps, migration/retraining). Never open or leave a PR with an empty description.

```
Title: <type>(<scope>): <short description>      — Conventional Commits 1.0.0,
       the same format as commit messages; with squash-merge the PR title
       becomes the commit on main.
       e.g.  feat(recommendations): add HLTB times to recommendation cards
             feat(backend): add chat session CRUD endpoints
             fix(rag): wire taste-profile retrieval into explanation prompt

Body:
- What changed and why (reference the spec phase)
- Spec: specs/<feature>.md — Phase N
- How to verify manually (steps for the reviewer)
- Migration required? Yes/No
- Model retraining required? Yes/No
```

---

## Handling multiple requests in one conversation

When the user asks for several things in a single message, **do not start coding immediately**. First, break the work down and align before touching any files.

### Step 1 — Decompose and size

Split the request into discrete tasks. For each task, identify:
- Which spec it belongs to (existing or new)
- Whether a new spec needs to be written first
- Rough complexity: **S** (< 1 hour, single layer), **M** (multi-layer or needs a migration), **L** (new feature, full-stack, needs a spec before anything else)

### Step 2 — Present the breakdown

Show the user a prioritised list before doing anything:

```
Here's how I'd break this down:

1. [S] Fix the sort bug on the library page — no spec needed, isolated frontend change
2. [M] Add notes field to UserGame — needs migration + schema + UI, fits in existing library spec
3. [L] Mood search history — new feature, needs a spec written first before any code

Proposed order: 1 → 2 → 3, each as its own PR.
Does this match your expectations, or should we reprioritise?
```

### Step 3 — Independent PRs in parallel; dependent tasks sequentially

- **Independent tasks** (disjoint files/areas with no shared migration or API dependency) may be implemented as separate PRs, each branched cleanly off `main`, when the user approves working in parallel.
- **Dependent tasks** remain sequential until the prerequisite PR is merged (or explicitly approved to stack).

### Rules

- **Never start a dependent task N+1 while task N is awaiting review.**
- **Never stack unrelated PRs** — branch each independent PR directly off `main`.
- **If a task turns out to be larger than estimated, stop and say so** — do not silently expand scope.
- **If two tasks have a dependency, make it explicit** (e.g. "task 3 depends on the migration from task 2 being merged first").

---

## Code style — TypeScript / React

### General

- **Indentation**: 2 spaces.
- **Quotes**: double quotes for JSX attributes and strings.
- **Semicolons**: omitted (the codebase does not use them).
- **Strict TypeScript**: `strict: true` — no `any`, no `@ts-ignore` without a comment explaining why.
- **Comments**: same rule as the Python side below — state the invariant, not the incident.

### Naming

| Thing | Convention | Example |
|---|---|---|
| React components | PascalCase | `GameCard`, `RecommendationCard` |
| Hooks | camelCase with `use` prefix | `useVirtualizer` |
| Utility functions | camelCase | `formatPlaytime`, `getStatusConfig` |
| TypeScript interfaces | PascalCase | `UserGame`, `SessionData` |
| TypeScript type aliases | PascalCase | `GameStatus`, `SortBy` |
| Constants | UPPER_SNAKE_CASE only for true module-level constants | `STATUS_CONFIG`, `PROXY_BASE` |
| Files (components) | PascalCase | `GameCard.tsx` |
| Files (utilities/routes) | camelCase or kebab-case | `api.ts`, `route.ts` |
| Test names | name the behavior under test, not the incident or the game | `test_ranks_by_theme_overlap`, not `test_real_case_dragon_age_ii_ranks_monster_hunter_above_undertale` |

### Import order

1. React / Next.js framework imports
2. Third-party libraries
3. Internal aliases (`@/components/...`, `@/lib/...`, `@/types`)
4. Relative imports

```typescript
// ✅ GOOD
import { useState } from "react"
import Image from "next/image"
import { Clock } from "lucide-react"
import { cn } from "@/lib/utils"
import type { UserGame } from "@/types"
```

### Component pattern

Use named exports for all components. Props interface declared inline above the component:

```typescript
// ✅ GOOD
interface GameCardProps {
  userGame: UserGame
  onClick?: () => void
}

export function GameCard({ userGame, onClick }: GameCardProps) {
  // ...
}

// ❌ BAD — default export, no interface
export default ({ userGame, onClick }) => { ... }
```

### API calls

Never call `fetch()` directly. Export a typed function from `lib/api.ts` and call that:

```typescript
// ✅ GOOD — in lib/api.ts
export function getLibrary(steamId: string): Promise<UserGame[]> {
  return apiFetch<UserGame[]>(`/api/library/${steamId}`)
}

// ❌ BAD — fetch() in a component
const res = await fetch("/api/proxy/library/...")
```

### Error handling

Catch `ApiError` (exported from `lib/api.ts`) to inspect the HTTP status:

```typescript
// ✅ GOOD
import { ApiError } from "@/lib/api"

try {
  const data = await getLibrary(steamId)
} catch (err) {
  if (err instanceof ApiError && err.status === 404) {
    // handle not found
  }
}
```

---

## Code style — Python / FastAPI

### General

- **Indentation**: 4 spaces.
- **Type hints**: required on all function signatures — parameters and return types.
- **Imports**: stdlib first, then third-party, then local.
### Comments and docstrings

- Module docstring for non-trivial modules; function docstrings only
  when the purpose is not obvious from the name.
- A comment states the invariant the code upholds and, at most, the
  one-clause failure mode it prevents. It does not tell the story of how
  the bug was found: no "confirmed live", no dates, no quoted user
  complaints, no game titles as evidence (game titles as fixture data are
  fine), no bare Phase N / Round N as a point in time.
- The story goes in the commit message, the PR description, or a spec.
  Cite specs by path on one line: "see specs/enhanced-recommendations.md
  Phase 8", never a bare phase number.
- Keep any fact the reader cannot re-derive from the code: a measured
  number, an external API quirk, a test-harness quirk.
- This rule applies to any tracked file, not just `backend/`/`frontend/`
  source — a Dockerfile, `docker-compose.yml`, a `requirements.txt` pin
  comment, or a `scripts/` helper narrates the incident just as easily as
  application code does. The two designated homes for that narrative are
  a spec (`specs/*.md`) and a migration docstring
  (`backend/alembic/versions/*`) — nowhere else. `scripts/check-comments.sh`
  enforces this across backend/frontend source and tests, `scripts/*.py`,
  `docker-compose*.yml`, and `backend/requirements*.txt`.

```python
# ✅ GOOD — invariant + the one failure it prevents (backend/api/steam.py)
# Steam's GetOwnedGames omits some titles the user owns (newer ones
# especially); GetRecentlyPlayedGames is merged in to catch them.

# ❌ BAD — incident narrative
# Regression test for real, confirmed-live user reports of "cut/cropped"
# images — the backend's own ingest filter only guarantees width > height.

# ✅ GOOD — same kernel, distilled
# Ingest only guarantees width > height; a wide card box needs a real
# landscape ratio.
```

### Naming

| Thing | Convention | Example |
|---|---|---|
| Functions / variables | `snake_case` | `get_user_or_404`, `seed_ids` |
| Classes | `PascalCase` | `UserGame`, `Settings` |
| Constants | `UPPER_SNAKE_CASE` | `MIN_PLAYTIME_SEED`, `FALLBACK_MODEL` |
| Private helpers | leading underscore | `_refreshing`, `_resolve_model` |
| Router files | one per feature domain | `api/library.py`, `api/recommendations.py` |
| Test names | name the behavior under test, not the incident or the game | `test_excludes_store_boilerplate_tags`, not `test_reproduces_the_live_minishoot_bug_and_confirms_the_fix` |

### FastAPI router pattern

```python
# ✅ GOOD — one router per file, logger at module level, dependency injection
router = APIRouter()
logger = logging.getLogger(__name__)

@router.get("/{steam_id}", response_model=list[UserGameRead])
def get_library(steam_id: str, db: Session = Depends(get_db)):
    user = get_user_or_404(steam_id, db)
    return _base_library_query(user, db).all()
```

### Database access

- Always use `Depends(get_db)` for the SQLAlchemy session — never instantiate `SessionLocal()` inside route handlers.
- Use `get_user_or_404()` (defined in `api/library.py`) for the standard "load user or raise 404" pattern.
- Prefer eager loading with `joinedload()` when the response schema includes nested objects.

```python
# ✅ GOOD — eager-load the game relationship to avoid N+1
db.query(UserGame).options(joinedload(UserGame.game)).filter(...).all()

# ❌ BAD — N+1 query per game
user_games = db.query(UserGame).filter(...).all()
for ug in user_games:
    print(ug.game.name)  # each access hits the DB
```

### Pydantic schemas

- Request bodies → `SomethingCreate` or `SomethingUpdate`.
- Response models → `SomethingRead`.
- Always set `model_config = ConfigDict(from_attributes=True)` on read schemas so SQLAlchemy ORM objects serialise correctly.

### Error handling

Raise `HTTPException` with a descriptive `detail` string. Never swallow exceptions silently in route handlers — log them first:

```python
# ✅ GOOD
logger.error("Sync failed for %s: %s", steam_id, exc)
raise HTTPException(status_code=502, detail="Steam API unavailable")

# ❌ BAD
try:
    ...
except Exception:
    pass
```

---

## Architecture essentials

### Request flow

```
Browser → /api/proxy/[...path] (Next.js server route)
        → FastAPI at BACKEND_URL
        → PostgreSQL / Redis / Ollama
```

- **All API calls from the browser go through the Next.js proxy** (`frontend/app/api/proxy/[...path]/route.ts`). The proxy injects `Authorization: Bearer <API_SECRET_KEY>`. The browser never sees `API_SECRET_KEY` or `BACKEND_URL`.
- **Every proxied request requires a valid session**. The proxy calls `getSession()` (from `lib/auth.ts`) before forwarding. Unauthenticated requests get a 401.
- **FastAPI authenticates via `API_SECRET_KEY`** — a shared Bearer token checked on every route in `main.py`.

### Session singleton (`frontend/lib/session.ts`)

`getSession()` fetches `/api/session` exactly once per page load and caches the promise module-level. Call `clearSessionCache()` on sign-out. Do not call `fetch("/api/session")` directly — always use this singleton.

### Authentication proxy (`frontend/proxy.ts`)

The Next.js **proxy** (formerly `middleware`) protects every route except `/login` and `/api/auth/*`. It reads the `ng_session` cookie, verifies the JWT with `jose`, and redirects unauthenticated requests to `/login`.

### Background work

Short jobs (post-sync IGDB/HLTB enrichment, recommendation refresh) use FastAPI `BackgroundTasks`.

Long/scheduled jobs run in Celery workers (`backend/tasks/sync_tasks.py`):
- `sync_library_task` — Steam library sync
- `enrich_igdb_task` — IGDB metadata for unenriched games
- `enrich_hltb_task` — HowLongToBeat times for unenriched games
- `retrain_models_task` — rebuild TF-IDF content model
- `refresh_recommendations_task` — generate and save fresh recs

---

## Backend conventions

### File layout

```
backend/
├── main.py          # FastAPI app, CORS, API key guard, router registration
├── config.py        # Settings (pydantic-settings; lru_cache singleton)
├── database.py      # SQLAlchemy engine + SessionLocal + get_db()
├── models.py        # ORM models (User, Game, UserGame, Recommendation, ChatSession, GameReview)
├── schemas.py       # Pydantic request/response schemas
├── api/             # One router per feature area
├── recommender/     # ML pipeline (content_model.py, hybrid.py, als_model.py)
├── services/        # Shared utilities (embeddings.py, rag.py, steam_reviews.py)
├── llm/             # Ollama client + prompt templates
└── tasks/           # Celery app + background tasks
```

### Adding a new API endpoint

1. Add a router in `backend/api/<feature>.py`.
2. Register it in `main.py` with `app.include_router(...)` and `dependencies=[Depends(verify_api_key)]`.
3. Add the corresponding Pydantic schema in `schemas.py`.
4. Add a client function in `frontend/lib/api.ts` — all calls go through `apiFetch()` which hits `/api/proxy`.
5. Write an integration test in `backend/tests/integration/api/` and a corresponding frontend unit test in `frontend/tests/unit/lib/api.test.ts`.

### Database migrations

Migrations live in `backend/alembic/versions/` and run automatically at container startup (`entrypoint.sh`).

```bash
# Create a new migration after changing models.py
cd backend && alembic revision --autogenerate -m "description"

# Apply pending migrations manually
alembic upgrade head
```

Migration filenames follow the pattern `000N_description.py`.

### Settings

`backend/config.py` exposes a `Settings` object via `get_settings()` (cached with `@lru_cache`). All env vars are listed in `.env.example`. Never hard-code secrets — always read from `get_settings()`.

### Status values

`UserGame.status` is one of: `backlog | playing | played | paused | abandoned`.

- `backlog`, `playing`, `played` are **auto-assigned** by sync (based on playtime + achievements).
- `paused`, `abandoned` are **user-set** and protected by `status_locked = True` — sync will not override them.
- The frontend enum is defined in `frontend/types/index.ts` as `GameStatus`.

---

## Frontend conventions

### File layout

```
frontend/
├── proxy.ts          # Auth gate (JWT cookie) — Next.js 16+ edge proxy
├── app/              # Next.js App Router pages
│   ├── (auth)/login/ # Steam OpenID login page
│   ├── library/      # Game grid with virtual scrolling + filters
│   ├── recommendations/ # ML picks + AI explanations + mood search
│   ├── stats/        # Library statistics
│   ├── chat/         # AI chat assistant with persistent sessions
│   ├── settings/     # Profile, hidden games, categories, performance, dataset
│   ├── game/[id]/    # Individual game detail page
│   └── api/
│       ├── proxy/[...path]/  # Server-side FastAPI proxy
│       ├── auth/steam/       # Steam OpenID handler
│       └── session/          # Session reader
├── components/       # Shared React components
├── lib/              # Client utilities
│   ├── api.ts        # All API calls (always use apiFetch via /api/proxy)
│   ├── session.ts    # Session singleton
│   ├── statuses.ts   # Status config + Tailwind classes + localStorage
│   ├── auth.ts       # Server-side session reader (used in proxy route)
│   └── secret.ts     # AUTH_SECRET access
└── types/index.ts    # Shared TypeScript interfaces
```

### Virtual scrolling

The library page uses `@tanstack/react-virtual` (`useVirtualizer`). Game cards are absolutely positioned. When modifying `GameCard.tsx` or the library grid, preserve the virtualizer's `getTotalSize()` container height and `getVirtualItems()` rendering pattern.

### Styling

- **Tokens** live in `frontend/app/globals.css` under `@theme` (Tailwind v4, CSS-first — there is no `tailwind.config.ts`). Surfaces `bg-base/surface/card/elevated/border`; accent `purple-*`; success `green-*`; semantic aliases `warning-*` (amber), `danger-*` (red), `info-*` (blue), `wishlist-*` (pink), `catalog-*` (cyan), `steam-*`. Never use a raw Tailwind palette family (`red-500`, `amber-400`, `yellow-*`, `blue-*`, …) or a hex value in a component — add or alias a token first. Platform and subscription brand colours are config and stay in `lib/platforms.ts` / `lib/subscriptions.ts`.
- **Recipes** for states that must match everywhere (`ACCENT_ACTIVE`, `SEGMENT_INACTIVE`, `FOCUS_RING`) live in `lib/theme.ts`.
- **Shell**: every authenticated page renders inside the app shell (`app/(app)/layout.tsx` → `AppShell`), which owns the NavBar, the mobile bottom nav, and `<main className="mx-auto w-full max-w-page px-4 md:px-6 pt-6 space-y-6">`. Pages never render NavBar, `<main>`, a `max-w-*` container, a `min-h-screen` wrapper, or a session gate. One page width: `max-w-page` (`--container-page`).
- **Primitives** (`components/ui/`): `Card` (the only card surface — `bg-bg-card`, `rounded-xl`, `p-4`; `bg-bg-surface` is chrome only), `Badge` (the only pill; `size="sm"` for chips, `variant="none"` for caller colours), `Button` (`asChild` for links; sizes xs/sm/default/lg/icon), `Progress` (`size`, `color`), `Tooltip` (+ `components/InfoTooltip`), `SegmentedControl` (every tab bar, filter row, and link strip — `semantics` picks the ARIA), `SectionHeader`, `EmptyState`, `PageSkeleton`, `Dialog`. `components/layout/PageHeader` is the one `h1`. Prefer extending a primitive over hand-writing its classes: `components/ui/` is the design system, not a frozen vendor layer — change it, and cover it with a unit test.
- **Type**: Orbitron for the page title and section headers, Inter for everything else. The smallest size is `text-2xs`; no `text-[Npx]`. **Radius**: `rounded-xl` cards/panels, `rounded-lg` controls, `rounded-md` chips, `rounded-full` status pills. No `rounded-2xl`.
- **Grids**: covers `grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5 gap-4`; list cards `grid-cols-1 lg:grid-cols-2 gap-4`; stat cards `grid-cols-2 md:grid-cols-4 gap-3`.
- Inline `style` only for virtualiser geometry (`@tanstack/react-virtual`), the transform inside `ui/progress`, and the two long-running-ingestion bars (Catalog, Master Database) whose moving shimmer overlay `ui/progress` has no slot for. Every other progress bar uses `ui/progress`.
- `scripts/check-styles.sh` greps for all of the above and runs in lint-staged (`CHECK_LAYOUT=1` adds the shell/width rules).
- Fonts are self-hosted via `@fontsource-variable/orbitron` and `@fontsource-variable/inter` (imported in `frontend/app/layout.tsx`) so builds work offline without fetching from Google Fonts; the `font-orbitron` / `font-inter` utilities come from the `@theme` block in `frontend/app/globals.css`.

### Visible statuses persistence

Which status tabs are visible in the library is persisted to `localStorage` via `loadVisibleStatuses()` / `saveVisibleStatuses()` from `lib/statuses.ts`. This is synced from the Settings → Categories page.

---

## ML & AI pipeline

### Recommendation engine (`backend/recommender/`)

1. **Seeds** — games with ≥ 30 min playtime, plus any rated ≥ 6★.
2. **Candidates** — unplayed backlog + paused/abandoned (excluding seeds).
3. **Scoring** — TF-IDF on IGDB genres + themes + game modes → cosine similarity.
4. **Fallback** — if content model not yet trained, sort candidates by IGDB rating.
5. **Output** — top 20 results saved to `recommendations` table.

The content model is serialised to `backend/model_artifacts/` directory (mounted as Docker volume `model_data`). If the model file is missing, the fallback kicks in automatically.

### RAG pipeline (`backend/services/rag.py`, `services/embeddings.py`)

1. Build a natural-language taste query from the player's top-played genres/themes.
2. Embed it with `all-MiniLM-L6-v2` (same model used to embed reviews).
3. Cosine-similarity search over `game_reviews.embedding` (BYTEA, 384-dim float32).
4. Inject top reviews (2 positive + 1 critical) into the Ollama prompt.

Embeddings are stored as raw `float32` bytes in `GameReview.embedding`. Use `bytes_to_vec()` / `vec_to_bytes()` from `services/embeddings.py` when reading or writing.

### Ollama client (`backend/llm/ollama_client.py`)

Three entry points:
- `generate_explanation(recommended_game, top_played, favorites, abandoned, game_reviews)` — RAG-grounded "why you'd like this"
- `chat(message, context_games)` — general gaming Q&A
- `mood_search(query, player_profile)` — backlog-first natural language search

`_resolve_model()` checks whether the configured model is downloaded and falls back to `mistral:7b`. Do not hard-code model names.

---

## Testing

### Philosophy

- Target ≥ 80% meaningful coverage at every layer (enforced as a hard gate in both Vitest and pytest-cov).
- Tests verify real behaviour — not just that code runs without crashing.
- Add or update tests for every change, even if not asked.
- TDD workflow: write a failing test first, then implement, then refactor.

### Coverage thresholds

```
Frontend (Vitest / v8):   lines 80%, functions 80%, branches 75%, statements 80%
Backend (pytest-cov):     lines 80% (fail_under = 80)
```

Coverage is reported for `components/`, `lib/`, `app/api/`, and `proxy.ts` on the frontend. `components/ui/` and `PerformancePanel.tsx` are excluded.

### Frontend test commands

```bash
cd frontend
npm test                      # unit + integration (single run)
npm run test:watch            # watch mode — re-runs on save (TDD inner loop)
npm run test:coverage         # with coverage report (must hit 80% gates)
npm run test:e2e              # Playwright E2E (starts its own app on :3100)
npm run test:e2e:headed       # E2E with browser visible
npm run test:e2e:ui           # Playwright UI mode (interactive)
npm run test:a11y             # axe-core WCAG 2.1 AA accessibility scans only
npm run test:new MyComponent  # scaffold a failing test file (TDD red phase)
```

### Backend test commands

```bash
cd backend
source .venv/bin/activate

python -m pytest tests/                                        # full suite
python -m pytest tests/unit/                                   # unit package only
python -m pytest tests/integration/                            # integration package only
python -m pytest tests/ -m "not integration"                   # exclude marker (same as unit tree today)
python -m pytest tests/ -m integration                         # marker: FastAPI + BDD under tests/integration/
python -m pytest tests/ --cov=. --cov-report=term-missing     # with coverage
python -m pytest tests/ -x                                     # stop on first failure
python -m pytest tests/ -k "library"                          # filter by name
```

From repo root: `npm run test:backend:unit` and `npm run test:backend:integration` wrap the `-m` filters above.

Backend tests use **in-memory SQLite** with `StaticPool` — no running database required.

### Test layout

```
frontend/tests/
├── unit/components/         # React Testing Library
├── unit/lib/                # api.ts, statuses.ts utilities
├── integration/api-routes/  # Next.js proxy, auth, session routes
└── e2e/
    ├── features/            # Gherkin .feature files
    └── *.spec.ts            # Playwright step implementations

backend/tests/
├── unit/recommender/        # content_model.py, hybrid.py
├── unit/services/           # rag.py, embeddings.py, steam_reviews.py
├── unit/test_schemas.py
├── integration/api/         # FastAPI route tests via httpx AsyncClient
├── test_bdd_library.py
├── test_bdd_recommendations.py
├── features/                # Gherkin .feature files
└── conftest.py              # fixtures (in-memory DB, test client, factories)
```

### API mocking

- Frontend unit tests: **msw** (Mock Service Worker) — mock at the network layer, not by replacing modules.
- Backend integration tests: **respx** — mock outbound HTTP calls to Steam, IGDB, HowLongToBeat.

### Accessibility

Every page is audited with `@axe-core/playwright` for WCAG 2.1 AA compliance. When adding interactive elements:
- Provide an accessible name (`aria-label` or visible text content).
- Status tabs must use `role="tablist"` + `aria-selected`.
- Modals must be keyboard-dismissible (Escape closes).
- Do not rely on colour alone to convey state.

---

## Running the project

### Docker Compose (recommended)

```bash
cp .env.example .env      # fill in your credentials
docker compose up -d
docker compose exec ollama ollama pull openhermes
# Visit http://localhost:3000
```

### Local development

**Backend:**
```bash
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
alembic upgrade head
uvicorn main:app --reload --port 8000
```

**Frontend:**
```bash
cd frontend
npm install
npm run dev    # http://localhost:3000
```

**Secrets from 1Password (optional):** `.env.tpl` maps each secret to an `op://` reference and `next-game secrets on` makes the app-starting commands run through `op run`. Agents never run `op` or `next-game secrets on`; the owner does. The test suite uses a fake `op`. See `docs/commands.md` and `specs/secrets-1password.md`.

**Local env vars** (`.env` at repo root):
- Use `BACKEND_URL=http://localhost:8000` (not `http://backend:8000`)
- Use `OLLAMA_BASE_URL=http://localhost:11434`

---

## Environment variables

All variables are documented in `.env.example`; the secret ones are also listed, as 1Password references, in `.env.tpl` (keep the two in step when you add a secret). Key ones:

| Variable | Notes |
|---|---|
| `STEAM_API_KEY` | Steam Web API key |
| `IGDB_CLIENT_ID` / `IGDB_CLIENT_SECRET` | Twitch developer credentials |
| `AUTH_SECRET` | JWT signing secret (≥ 32 chars) |
| `API_SECRET_KEY` | Shared Bearer token between Next.js proxy and FastAPI |
| `NEXTAUTH_URL` | Public frontend URL |
| `BACKEND_URL` | Server-side URL to FastAPI — never exposed to the browser |
| `DATABASE_URL` | PostgreSQL connection string |
| `REDIS_URL` | Redis connection string |
| `OLLAMA_BASE_URL` | Ollama host (default `http://localhost:11434`) |
| `OLLAMA_MODEL` | LLM model (default `openhermes`) |

---

## Database schema summary

| Table | Key columns |
|---|---|
| `users` | `steam_id`, `display_name`, `avatar_url`, `last_sync_at` |
| `games` | `steam_appid`, `igdb_id`, IGDB metadata arrays (`genres`, `themes`, `game_modes`), HLTB times, enrichment timestamps |
| `user_games` | `user_id`, `game_id`, `playtime_minutes`, `status`, `status_locked`, `hidden`, `is_favorite`, `personal_rating` |
| `recommendations` | `user_id`, `game_id`, `score`, `content_score`, `explanation_text` |
| `chat_sessions` | `id` (UUID, client-generated), `user_id`, `title`, `messages` (JSON text) |
| `game_reviews` | `steam_appid`, `review_text`, `voted_up`, `embedding` (BYTEA 384-dim), `source` (`library`\|`expanded`) |

---

## Key gotchas

- **`status_locked`**: When a user manually sets `paused` or `abandoned`, `status_locked` is set to `true`. The sync routine must never overwrite a locked status.
- **IGDB arrays**: `genres`, `themes`, `game_modes`, `player_perspectives` are `ARRAY(String)` columns in PostgreSQL. SQLite (used in tests) doesn't support native arrays — the test `conftest.py` handles this with JSON conversion. Do not remove that handling.
- **Model path**: The serialised TF-IDF model is saved to `backend/model_artifacts/` (Docker volume `model_data`). If this volume doesn't exist, recommendations fall back to IGDB-rating order. This is expected on first run.
- **Ollama model fallback**: `_resolve_model()` in `ollama_client.py` checks available models at call time. If `openhermes` is not downloaded yet, it transparently tries `mistral:7b`. If neither is present, the API returns a graceful error string (not an exception).
- **Proxy path stripping**: `apiFetch()` in `api.ts` strips a leading `/api/` prefix before prepending `/api/proxy/`. Pass paths as `/api/library/...` or `library/...` — both work.
- **Chat sessions dual-storage**: Sessions are stored in `localStorage` for immediate offline access and synced to PostgreSQL. When loading, DB wins; `localStorage` is a fallback only.
- **`BACKEND_URL` is server-only**: It has no `NEXT_PUBLIC_` prefix. It must never appear in client-side code. The proxy route in `frontend/app/api/proxy/[...path]/route.ts` is the only file that reads it.
- **Alembic auto-run**: `backend/entrypoint.sh` runs `alembic upgrade head` before starting the server. Always create a migration for schema changes — don't rely on `Base.metadata.create_all()` in production.
- **`get_settings()` is cached**: The `@lru_cache` on `get_settings()` means env-var changes mid-process won't be picked up. In tests, patch `config.get_settings` or set env vars before the first call.

---

## What not to do

- **Do not** run the 1Password CLI (`op`, `op.exe`) in any form, read another process's environment (`/proc/*/environ`, `docker exec … env`, `docker inspect`), or ask the owner to sign in to 1Password or approve a prompt in a shell you use. Secrets live only in the `NextGame` vault; agents work with the fake values the test suites already set. See `specs/secrets-1password.md`.
- **Do not** push anything but a `feat|fix|docs|chore|claude/` branch, force-push, push `main`, or merge/approve a PR. Opening the PR is fine; the owner and the reviewer merge.
- **Do not** run anything that could delete or wipe the database, and do not look for a way around `scripts/db-guard.py` when it refuses a command. Ask the owner instead; `next-game backup wipe` and `backup restore` are theirs to run. See `specs/database-protection.md`.
- **Do not** use `--no-verify` or `HUSKY=0` on `git commit` or `git push`. Hooks exist so the full gate (lint, unit, backend, E2E, a11y) passes before code is pushed; bypassing them defeats that. Fix failing hooks or tests, and ensure the app is running for E2E/a11y when pushing. (The only exception is the Dependabot lock-sync workflow in CI, which sets `HUSKY=0` when it pushes the updated lock file from the runner — that is in workflow config, not local use.)
- **Do not** call `fetch()` directly in React components — use `apiFetch()` via `lib/api.ts`.
- **Do not** read `BACKEND_URL` or `API_SECRET_KEY` in client-side code.
- **Do not** create a new Celery task for something that can be a FastAPI `BackgroundTask` (short, single-shot jobs).
- **Do not** bypass the `verify_api_key` dependency when registering new routers in `main.py`.
- **Do not** hand-roll a card, pill, tab bar, tooltip, or progress bar — use the primitive in `components/ui/` and extend it there (with a test) when it falls short.
- **Do not** write raw SQL — use SQLAlchemy ORM queries.
- **Do not** commit `.env` or any file containing real secrets.
- **Do not** hard-code the Ollama model name — always use `_resolve_model()` or `get_settings().ollama_model`.
- **Do not** drop below the 80% coverage gate — add tests to compensate for any new uncovered code.
