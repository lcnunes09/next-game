# Development Guide

This guide covers local development workflows, coding standards, and contribution guidelines for NextGame.

---

## Running the app: the `next-game` command

`scripts/next-game` wraps Docker Compose so you can run the whole stack from any folder. Install it once:

```bash
~/dev/next-game/scripts/next-game install   # links next-game and next-game-update into ~/.local/bin
```

| Command | What it does |
|---|---|
| `next-game up` | Starts Docker Desktop if needed, starts every service, and waits until the backend is healthy |
| `next-game up --no-llm` | Same, but leaves Ollama stopped to save memory |
| `next-game down` | Stops and removes the containers; database and model volumes are kept |
| `next-game rebuild` | Backs up the database, rebuilds exactly what is checked out (any branch, uncommitted changes included, never pulls), and waits. Use it to make localhost match your code |
| `next-game update` | Same as `rebuild`, but first pulls the latest `main` when you are on a clean `main` |
| `next-game status` | Lists the containers, the backend's health, and which commit the running app was built from (with a warning when that is not the code checked out), and whether the daily backup is on or off |
| `next-game logs [service]` | Follows the logs (default `backend`) |
| `next-game restart [service]` | Restarts one service (default `backend`) |
| `next-game llm up\|down\|status` | Starts, stops or checks Ollama on its own |
| `next-game lan on <address>\|off\|status` | Lets another device on your home network open the app (the app only; off by default). See [lan-access.md](lan-access.md) |
| `next-game backup` | Saves a verified copy of the database to `~/next-game-backups` |
| `next-game retention [N]` | Shows how many backups are kept, or saves a new number (1 or more) in `~/.config/next-game/backup-keep`. No shell setup needed. `NG_BACKUP_KEEP`, if set, still wins |
| `next-game prune [--keep N]` | Deletes the oldest backups, keeping the newest N (default 5, or the number saved with `next-game retention N`; `--keep N` overrides it for one run). Runs after every backup too |
| `next-game schedule on\|off\|status` | Backs up automatically once a day through cron |
| `next-game offsite set <folder>\|off\|status\|now` | Also copies every backup to another folder, such as one on Windows |
| `next-game restore <file>` | Replaces the database with a backup, after backing up and asking you to type the database name |
| `next-game wipe-db` | Starts over with an empty database, after backing up and asking you to type the database name |
| `next-game scheduled-backup` | What the cron line from `schedule on` runs every hour. You rarely need it yourself |
| `next-game install` | Links `next-game` and `next-game-update` into `~/.local/bin` |
| `next-game help` | Lists every command (also `-h` and `--help`) |

**Reading `next-game help`.** The help starts with the list of services (`restart` and `logs` take one of these names), then groups commands into sections (run the app, rebuild, two backup sections, replace or delete the database, setup). Every command shows an `Example:` line in cyan, section titles are yellow and command names green. A command that deletes or overwrites data (`wipe-db`, `restore`, `prune`, and `retention`, which can delete older backups) has a red `WARNING:` line, which is plain text too, so it still shows without colors. Colors turn off by themselves when the output is not a terminal (a pipe or a file), when `NO_COLOR` is set, or when `TERM=dumb`. Folders in your home directory are shown as `~/...`, so the help reads the same for everyone. When you add a command to `scripts/next-game`, add it to `usage()` with an example in the same change (and a new service in `docker-compose.yml` to `ALL_SERVICES`, which a test compares with the compose file): the test "help lists every command the script accepts" fails otherwise, and a command that deletes data must also carry a `WARNING:` line.

**Health and auto-restart.** The backend's `/health` turns green once the API accepts requests and the embedding model has loaded; it never depends on Ollama. If the backend is still not healthy after 3 minutes, the command restarts it, at most twice, then stops and points you to the logs. The limits are environment variables: `NG_HEALTH_TIMEOUT` (seconds, default 180) and `NG_MAX_RESTARTS` (default 2).

**The LLM when idle.** Today the model stays in memory all the time: Celery Beat's `warm-ollama-frequently` job pings Ollama every 10 minutes, which resets Ollama's 30-minute unload timer (`OLLAMA_KEEP_ALIVE`). To free that memory, run `next-game llm down`; chat and AI explanations stop working until `next-game llm up`.

**Which code is running.** `rebuild` and `update` stamp every image with the commit, branch, a hash of the working tree and the build time (image labels set in `docker-compose.yml`). `status` reads those labels back from the running containers and compares them with what is checked out, so it reports what is actually running. When they differ, or the images were built some other way (a plain `docker compose build`), it prints a warning and tells you to run `next-game rebuild`. `up` starts the images it already has and prints the same warning when they are out of date. The backend container mounts `backend/` from disk, so Python edits reach it on a restart, but the frontend is baked into its image and only changes on a rebuild.

`next-game-update` is the same as `next-game update` and is kept for habit.

### Protecting the database

The database lives in one Docker volume, `next-game_postgres_data`. Four layers keep it safe (design and reasons: `specs/database-protection.md`):

1. **Claude Code hook.** `scripts/db-guard.py` runs before every Bash command a Claude agent runs in this repo and refuses the ones that could delete the data: `docker compose down -v`, `docker volume rm`/`prune`, `docker system prune --volumes`, `DROP`/`TRUNCATE`/`DELETE FROM` without `WHERE` sent to `psql` or Python, `dropdb`, `pg_restore --clean`, `alembic downgrade`, deleting the volume's files, unregistering Docker Desktop's WSL distro, and `next-game wipe-db`/`restore`. Agents cannot edit `.claude/settings.json`, so they cannot turn it off. A text that only mentions such a command, like a commit message quoting `docker compose down -v`, is refused too; put that text in a file and pass the file.
2. **External volume.** `docker compose down -v` skips external volumes, so typing it in your own terminal no longer deletes the database.
3. **`next-game` commands.** `down` takes no options. `wipe-db` and `restore` are the only ways the command deletes data, and both save a backup first and need you to type `nextgame` at the terminal. `rebuild` and `update` save a backup before they rebuild, because new migrations run when the backend starts.
4. **Backups.** `next-game backup` writes `pg_dump` files to `~/next-game-backups` (change it with `NG_BACKUP_DIR`), readable only by you, and checks each one reads back. Restore one with `next-game restore <file>`.
5. **Housekeeping and copies.** After every backup, `next-game` keeps only the newest 5 (change it with `next-game retention N`). It deletes nothing unless the newest ones read back, keeps any old dump it cannot verify, and never touches the `pre-restore` and `pre-wipe` safety copies. `next-game schedule on` adds one cron line that runs hourly and saves a backup only when none is under 23 hours old; it skips quietly when Docker or the database is stopped, and logs to `~/next-game-backups/schedule.log`. On WSL cron must be running (`sudo service cron start`). `next-game offsite set /mnt/c/Users/<you>/next-game-backups` copies each new backup to a Windows folder, checks the copy matches, and never deletes from it. Those files hold your whole library, so keep that folder private (and do not put it in a shared sync folder you would not trust with the data).

**What is not covered.** The hook is a seatbelt against mistakes, not a sandbox: a command hidden in a script file or an encoded string gets past it, and it does nothing for commands you type yourself. `docker volume rm next-game_postgres_data` typed in your own terminal while the stack is stopped still deletes the data, and so does resetting Docker Desktop. Backups cover those cases, and only if they exist: without `offsite` set they are on the same disk, and even with it the Windows folder is usually the same physical disk, so a disk failure still needs a copy on another drive.

The script is covered by `npm run test:scripts` (bats, with fake `docker` and `sleep` so no daemon is needed) and `npm run lint:scripts` (shellcheck).

---

## Local Development Setup

### Recommended: Hybrid Mode (Fast Iteration)

**Run the frontend locally with hot reload**, while keeping backend services in Docker. This gives you instant feedback on code changes without slow Docker rebuilds.

#### 1. Start backend services in Docker

```bash
docker compose up -d backend celery celery-beat postgres redis ollama
```

This starts everything except the frontend.

#### 2. Configure `.env` for local frontend

Your `.env` should use `localhost` URLs (not Docker service names):

```bash
BACKEND_URL=http://localhost:8000
DATABASE_URL=postgresql://nextgame:nextgame@localhost:5432/nextgame
REDIS_URL=redis://localhost:6379/0
OLLAMA_BASE_URL=http://localhost:11434
```

#### 3. Run the frontend locally

```bash
cd frontend
npm install  # one-time, or when dependencies change
npm run dev  # hot reload on http://localhost:3000
```

**Every file save auto-reloads in ~1 second.** No rebuild needed.

#### 4. When to use full Docker vs local dev

| Mode | Command | Use when |
|------|---------|----------|
| **Local dev** (recommended) | `npm run dev` in `frontend/` | Actively coding — instant hot reload |
| **Full Docker** | `docker compose up -d` | Testing production build, deploying, or need exact prod replica |

#### Troubleshooting local dev

- **401 Unauthorized**
  - Delete `frontend/.env.local` if it exists — it overrides the root `.env` and causes auth mismatches
  - The `npm run dev` script loads from the root `.env` automatically
  - **After fixing**: Clear your browser cookies (`ng_session`) and log in again
- **Changes not showing?** Hard refresh: `Ctrl+Shift+R` (or `Cmd+Shift+R` on Mac)
- **Build errors?** Clear Next.js cache: `rm -rf frontend/.next` then restart `npm run dev`
- **Port conflict?** Stop the Docker frontend first: `docker compose stop frontend`
- **Switching between Docker and local?** Clear your browser cookies (`ng_session`) and log in again

---

## Fully Local Development (No Docker)

If you prefer to run everything locally without Docker:

### Backend

> **Note:** Linux/macOS systems often only have `python3`, not `python`. Creating a virtual environment (as shown below) sets up an isolated `python` command so all subsequent commands work as-is.
>
> On Debian/Ubuntu you may first need to install these system packages (one-time):
> ```bash
> sudo apt install python3.12-venv python3.12-dev
> ```
> `python3.12-venv` is required to create the virtual environment; `python3.12-dev` provides C headers needed to compile packages like `implicit`.

```bash
cd backend

# Create and activate a virtual environment (one-time setup)
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate

pip install -r requirements.txt

# Run database migrations (Postgres must be running)
alembic upgrade head

# Start FastAPI with hot-reload
uvicorn main:app --reload --port 8000
```

### Frontend

```bash
cd frontend
npm install
npm run dev        # http://localhost:3000
```

### Ollama (local)

```bash
# Install from https://ollama.com/download, then:
ollama pull openhermes
# Ollama listens on http://localhost:11434 by default
```

---

## Code Style Guidelines

### TypeScript / React

#### General

- **Indentation**: 2 spaces
- **Quotes**: double quotes for JSX attributes and strings
- **Semicolons**: omitted (the codebase does not use them)
- **Strict TypeScript**: `strict: true` — no `any`, no `@ts-ignore` without a comment explaining why

#### Naming Conventions

| Thing | Convention | Example |
|-------|------------|---------|
| React components | PascalCase | `GameCard`, `RecommendationCard` |
| Hooks | camelCase with `use` prefix | `useVirtualizer` |
| Utility functions | camelCase | `formatPlaytime`, `getStatusConfig` |
| TypeScript interfaces | PascalCase | `UserGame`, `SessionData` |
| TypeScript type aliases | PascalCase | `GameStatus`, `SortBy` |
| Constants | UPPER_SNAKE_CASE | `STATUS_CONFIG`, `PROXY_BASE` |
| Files (components) | PascalCase | `GameCard.tsx` |
| Files (utilities/routes) | camelCase or kebab-case | `api.ts`, `route.ts` |

#### Import Order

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

#### Component Pattern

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

#### API Calls

Never call `fetch()` directly. Export a typed function from `lib/api.ts` and call that:

```typescript
// ✅ GOOD — in lib/api.ts
export function getLibrary(steamId: string): Promise<UserGame[]> {
  return apiFetch<UserGame[]>(`/api/library/${steamId}`)
}

// ❌ BAD — fetch() in a component
const res = await fetch("/api/proxy/library/...")
```

### Python / FastAPI

#### General

- **Indentation**: 4 spaces
- **Type hints**: required on all function signatures — parameters and return types
- **Imports**: stdlib first, then third-party, then local
- **Docstrings**: top-level module docstring for non-trivial modules; function docstrings only when the purpose is not obvious from the name
- **Comments**: state the invariant the code upholds and, at most, the one-clause failure mode it prevents — not the story of how the bug was found (no "confirmed live", no dates, no quoted user complaints, no game titles as evidence, no bare Phase N / Round N). The story belongs in the commit message, the PR description, or a spec citation by path. Keep any fact the reader can't re-derive from the code: a measured number, an external API quirk, a test-harness quirk. See `AGENTS.md` → Comments and docstrings for worked examples.

#### Naming Conventions

| Thing | Convention | Example |
|-------|------------|---------|
| Functions / variables | `snake_case` | `get_user_or_404`, `seed_ids` |
| Classes | `PascalCase` | `UserGame`, `Settings` |
| Constants | `UPPER_SNAKE_CASE` | `MIN_PLAYTIME_SEED`, `FALLBACK_MODEL` |
| Private helpers | leading underscore | `_refreshing`, `_resolve_model` |
| Router files | one per feature domain | `api/library.py`, `api/recommendations.py` |

#### FastAPI Router Pattern

```python
# ✅ GOOD — one router per file, logger at module level, dependency injection
router = APIRouter()
logger = logging.getLogger(__name__)

@router.get("/{steam_id}", response_model=list[UserGameRead])
def get_library(steam_id: str, db: Session = Depends(get_db)):
    user = get_user_or_404(steam_id, db)
    return _base_library_query(user, db).all()
```

---

## Development Workflow

### Before Writing Code

1. **Spec check** — Determine if a spec is needed (see [Spec-Driven Development](#spec-driven-development))
2. **Read existing files** — Don't guess at conventions
3. **Run tests** — Establish a green baseline for the area you're touching
4. **Write tests first** (TDD) — For non-trivial changes, write or update the test first (red → green → refactor)

### After Making Changes

Always run the quality gates for whatever layer you touched:

```bash
# Frontend — after any change to components/, lib/, app/api/, or proxy.ts
cd frontend
npm run lint # ESLint + TypeScript check
npm test # unit + integration suite (must stay green)
npm run test:coverage # confirm you haven't dropped below the 80% gate

# Backend — after any change to api/, models.py, schemas.py, recommender/, services/, llm/
cd backend
source .venv/bin/activate
python -m pytest tests/ -x # stop on first failure
python -m pytest tests/ --cov=. --cov-report=term-missing # confirm 80% gate
```

If either suite was green before your change and is red after, **fix it before moving on**.

---

## Spec-Driven Development

This project uses **spec-anchored development**: a spec document is written (or updated) before any non-trivial implementation begins, and it stays alive as the feature evolves.

### When to Write a Spec

Write or update a spec before touching code when the change:
- Introduces a new user-facing feature
- Modifies the ML/AI pipeline (recommender, RAG, embeddings, prompts)
- Adds or changes a database table or migration
- Touches the authentication or proxy layer
- Requires coordinated changes across frontend and backend

A spec is **not** required for: bug fixes with an obvious cause, style/copy changes, adding a test for existing behaviour, dependency bumps, or CI/tooling config changes.

### Spec Lifecycle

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

### What a Spec Contains

Use `specs/TEMPLATE.md` as the starting point. Every spec must have:

1. **Problem / motivation** — what gap does this solve, concretely?
2. **Requirements** — must-have, nice-to-have, and explicit out-of-scope items
3. **Architectural considerations** — key design decisions as a decision table (options, chosen, reason)
4. **Implementation plan** — broken into small, independently-testable phases (each phase = one PR)
5. **Open questions** — things that need an answer before or during implementation
6. **Change log** — date-stamped record of every significant revision

---

## Commit Guidelines

### Commit Often, Commit Small

The single most important commit rule: **commit every logical unit of work as soon as it is green.** Do not batch multiple unrelated changes into one commit.

Practical triggers for a commit:
- A new test is written and passes
- A schema change + migration is complete and tested
- A single endpoint is added and its integration test passes
- A component is built and its unit tests pass
- A refactor is complete and all existing tests still pass
- A spec file is created or significantly updated

### Commit Message Format

Use conventional commits with a scope:

```
<type>(<scope>): <short description>
```

| Type | Use when |
|------|----------|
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
```

### Pre-commit and Pre-push Hooks

The project uses Husky for Git hooks:

**Pre-commit** (runs on `git commit`):
- **Frontend** (when `frontend/**/*.{ts,tsx}` is staged): `npm run lint` then `vitest run --changed`
- **Backend** (when `backend/**/*.py` is staged): `pytest tests/ -x -q`

**Commit-msg** (runs on every `git commit`): the first line must follow Conventional Commits 1.0.0 (`scripts/check-commit-msg.sh`). Merge, revert and `fixup!`/`squash!` subjects are let through.

**Pre-push** (runs on `git push`):
1. Frontend lint — ESLint + type check
2. Frontend unit + integration — Vitest with coverage
3. Backend tests — pytest with coverage
4. E2E — Playwright (Chromium)
5. Accessibility — axe WCAG 2.1 AA

**Never use `--no-verify` or `HUSKY=0`** to skip hooks — fix failing hooks or tests instead.

---

## Pull Request Workflow

### One Phase = One PR

Each PR must correspond to **one phase** from a spec. Never bundle multiple spec phases into a single PR.

### Before Opening a PR

1. Run the full gate: `npm run pre-push` (or push and let the pre-push hook run)
2. Check that coverage has not dropped below the 80% gate
3. Confirm the spec status is updated (`in-progress` → `done` for the completed phase)
4. Verify the commit history is clean — no "wip", "fix", or "temp" commits

### PR Title and Body Format

```
Title: <type>(<scope>): <short description>      — Conventional Commits 1.0.0,
       the same format as commit messages; with squash-merge the PR title
       becomes the commit on main.
       e.g.  feat(recommendations): add HLTB times to recommendation cards
             feat(backend): add chat session CRUD endpoints

Body:
- What changed and why (reference the spec phase)
- Spec: specs/<feature>.md — Phase N
- How to verify manually (steps for the reviewer)
- Migration required? Yes/No
- Model retraining required? Yes/No
```

---

## Branch protection (owner, one-time)

Agents may push feature branches and open PRs, so `main` is protected on the
GitHub side, where no local hook or agent permission can be bypassed. In the
repository's **Settings → Rules → Rulesets** (or Branches → Branch protection
rule) for `main`:

- Require a pull request before merging, with at least one approval (the
  reviewer — a human or a review agent — not the PR author).
- Require status checks to pass, and select these names (a check skipped by the
  workflow's change detection counts as passing):
  `Frontend — Lint, Unit & Integration`, `Backend — Unit & Integration (pytest)`,
  `gitleaks`.
- Block force pushes and deletions; do not allow bypass, including for admins.

An agent cannot change these settings (`gh repo edit` and `gh api …protection…`
are denied for it), and it cannot merge or approve (`gh pr merge`/`review` are
denied).

---

## Database Migrations

Migrations live in `backend/alembic/versions/` and run automatically at container startup.

```bash
# Create a new migration after changing models.py
cd backend && alembic revision --autogenerate -m "description"

# Apply pending migrations manually
alembic upgrade head
```

Migration filenames follow the pattern `000N_description.py`.

---

## Common Development Tasks

```bash
# Apply pending migrations
cd backend && alembic upgrade head

# Create a new migration
alembic revision --autogenerate -m "description"

# Trigger a manual Steam sync
POST /api/library/{steam_id}/sync

# Force recommendation refresh
POST /api/recommendations/{steam_id}/refresh

# Check recommendation status
GET /api/recommendations/{steam_id}/refresh-status

# Dataset management
GET  /api/dataset/stats                     # coverage overview
GET  /api/dataset/{steam_id}/pull-status    # pull job progress
POST /api/dataset/{steam_id}/pull-library   # start incremental pull
POST /api/dataset/{steam_id}/cancel-pull    # cancel running pull
POST /api/dataset/embed                     # generate embeddings
GET  /api/dataset/embed-status              # embedding job progress
GET  /api/dataset/search?q=<game name>      # check game coverage
GET  /api/dataset/export?format=alpaca      # download training JSONL
```

---

## Further Reading

- [Architecture Overview](architecture.md) — System design and data flow
- [Testing Guide](testing.md) — Running and writing tests
- [Project Structure](project-structure.md) — File organization
- [API Documentation](api.md) — Backend endpoints
