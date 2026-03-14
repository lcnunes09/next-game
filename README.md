# NextGame

A personal gaming companion that connects to your Steam library, enriches every game with metadata, and uses a local ML + LLM pipeline to surface your best backlog picks and power a gaming-expert AI assistant.

**Tech stack:** Next.js 15 · FastAPI · PostgreSQL · Redis · Ollama · sentence-transformers · Docker Compose

---

## Features

### Library
- **Steam Library Sync** — imports your full library, playtime, and achievement stats via the Steam Web API
- **Auto-status assignment** — games are automatically tagged: `Backlog` (0 h), `Playing` (>0 h, <100% achievements), `Played` (100% achievements); users can manually override to `Paused` or `Abandoned`
- **Favorites** — star any game; filter the library to favorites only
- **Hide games** — remove games from your library view without deleting them
- **Virtual scrolling** — renders thousands of games at 60 fps using `@tanstack/react-virtual`
- **Client-side search & filter** — instant, zero-latency search across your full library

### Enrichment
- **IGDB** — genres, themes, game modes, developer, IGDB community rating; triggered automatically after every sync
- **HowLongToBeat** — main-story, main + extras, and completionist time estimates; enriched after each sync and for newly generated recommendations

### Recommendations
- **Backlog-first engine** — recommends games from your *own unplayed library*, ranked by similarity to what you've actually enjoyed (not guesses from external catalogs)
- **Content-based similarity** — TF-IDF vectors from IGDB genres, themes, and game modes; the system builds a "taste profile" from your most-played games and finds the closest backlog matches
- **Rating as a taste signal** — games you rated ≥ 6★ are treated as taste seeds even if you abandoned them
- **Match score** — cosine similarity expressed as a %, with an info tooltip explaining the calculation in plain language
- **HLTB stats on cards** — each recommendation card shows Story / Extra / 100% time estimates with distinct icons
- **AI explanations (RAG-powered)** — Ollama generates a personalised "Why you'd like this" grounded in:
  - Your actual playtime hours, favorites, and games you set aside
  - Steam community reviews *semantically retrieved* to match your taste profile (not just most-upvoted)
- **Regenerate button** — force a fresh AI explanation for any recommendation

### AI Assistant
- **Mood search** — natural language query searched *against your backlog first* (`(in your backlog ✓)` label), then external suggestions if needed; results rendered with markdown formatting
- **Gaming chat** — conversational AI with your top-played games as context
- **Persistent chat history** — sessions saved to PostgreSQL; `localStorage` used as offline fallback
- **Sidebar** — browse, create, and delete saved chat sessions

### Statistics
- Library overview: total games, playtime, recently active games
- Status breakdown with per-status progress bars
- Achievement stats: total unlocked, perfect games, avg completion rate, rarity score
- Top 5 most-played all-time and in the current year
- Top genres breakdown

### Settings
- **Profile** — user info, disconnect Steam, delete account, recalculate statuses
- **Hidden Games** — review and restore hidden games
- **Categories** — show/hide status tabs across the library
- **Performance** — live browser performance dashboard (Web Vitals, API durations, memory, virtual rendering stats)
- **AI Dataset** — full data collection and RAG pipeline management (see below)

---

## Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│  Browser                                                        │
│  Next.js 15 (App Router)                                        │
│  └── /api/proxy/[...path]  ← server-side proxy (keeps          │
│        API_SECRET_KEY off the client)                           │
└──────────────────┬──────────────────────────────────────────────┘
                   │ HTTPS + Bearer token
┌──────────────────▼──────────────────────────────────────────────┐
│  FastAPI (Python 3.12)                                          │
│  ├── /api/library        Steam sync + IGDB/HLTB enrichment      │
│  ├── /api/recommendations Backlog-first ML recommendations      │
│  ├── /api/stats           SQL-aggregated, Redis-cached          │
│  ├── /api/llm             Ollama chat + mood search             │
│  ├── /api/chats           Persistent chat sessions              │
│  └── /api/dataset         Reviews, embeddings, RAG, export      │
│                                                                 │
│  Recommender pipeline                                           │
│  ├── content_model.py     TF-IDF + cosine similarity            │
│  └── hybrid.py            Seed selection + backlog scoring      │
│                                                                 │
│  RAG pipeline                                                   │
│  ├── services/embeddings.py  all-MiniLM-L6-v2 (384-dim)        │
│  └── services/rag.py         taste-profile retrieval            │
└──────────────────┬──────────────────────────────────────────────┘
        ┌──────────┼──────────┐
        ▼          ▼          ▼
   PostgreSQL    Redis     Ollama
   (primary DB)  (cache)   (local LLM)
```

### Key architectural decisions

| Decision | Rationale |
|---|---|
| Backlog-first recommendations | The game catalog only contains the user's own Steam library. Recommending "new games to buy" is out of scope; surfacing hidden gems *already owned* is far more useful. |
| RAG over fine-tuning | Feeding semantically retrieved reviews into the prompt is more accurate and maintainable than fine-tuning — the base model already knows games well, so grounding it in real player quotes is the right tool. |
| Server-side Next.js proxy | `API_SECRET_KEY` never reaches the browser. All FastAPI calls go through `/api/proxy/[...path]`. |
| Module-level `getSession()` singleton | Prevents repeated JWT decodes on every server component render. Cached for the duration of the request. |
| SQL aggregation for stats | Stats endpoint runs a single aggregated query rather than loading all games into Python. Results are Redis-cached (5 min TTL). |
| FastAPI `BackgroundTasks` for enrichment | Keeps sync and recommendation refresh non-blocking without needing a separate Celery worker for short jobs. |
| `localStorage` + DB for chat sessions | Chat is usable offline immediately; a background sync to PostgreSQL gives true persistence across devices and cache clears. |
| `@tanstack/react-virtual` | Virtual scrolling for the game grid — only renders visible cards, keeping the DOM lean regardless of library size. |

---

## Recommendation engine

```
Your most-played games (seeds)
  ├── games with playtime ≥ 30 min
  └── games rated ≥ 6★ (even if paused/abandoned)
          │
          ▼
  TF-IDF taste profile
  (average of seed game vectors: genres + themes + game modes)
          │
          ▼  cosine similarity
  Your backlog games (candidates)
  (playtime = 0, not hidden; also paused/abandoned if not a seed)
          │
          ▼
  Top 20 matches → saved to DB → shown in "For You"

  Fallback: if TF-IDF model isn't ready → sort backlog by IGDB rating
```

**Why not ALS (collaborative filtering)?** ALS needs multiple users sharing a catalog. With a single user and a fixed owned library, content-based similarity on your own taste profile is more accurate and immediately interpretable.

---

## AI Dataset & RAG pipeline

### Overview

The dataset pipeline collects Steam community reviews, converts them into semantic vectors, and uses **Retrieval-Augmented Generation (RAG)** to ground AI explanations in real player opinions matched to your taste — not generic summaries.

```
Step 1 — Collect reviews
  Pull from your library (Settings → AI Dataset → Pull Library)
  → fetches top 25 English reviews per game you own
  → stored in game_reviews table with training_input / training_output fields
  → incremental: already-covered games are skipped automatically
  → auto-triggers embedding step when done

Step 2 — Generate embeddings
  Settings → AI Dataset → Semantic Search → Generate Embeddings
  → each review text is encoded with all-MiniLM-L6-v2 (384-dim float32)
  → vectors stored in game_reviews.embedding (BYTEA)
  → ~30 seconds for 150 reviews on CPU

Step 3 — RAG at inference time
  User opens "Why you'd like this" for a recommendation
  → system builds a taste-profile query from your top-played games:
      "action RPG story-driven dark fantasy combat, games like NieR:Automata, Hades"
  → embeds that query with the same model
  → cosine similarity search → top 2 positive + 1 critical reviews retrieved
  → reviews injected into the LLM prompt alongside your player profile
  → Ollama writes an explanation grounded in what actual players experienced
```

### Why RAG and not fine-tuning?

| Approach | What it does | Best for |
|---|---|---|
| **RAG** (what we use) | Retrieves real evidence at query time, injects into prompt | Personalisation, factual grounding, no GPU needed |
| **LoRA fine-tuning** | Bakes new behaviour into model weights | Changing output format/style, very narrow domains |
| Fine-tuning on Steam reviews | Teaches model to write like a reviewer | ❌ Wrong objective — already knows games |

The base `openhermes` model already has extensive gaming knowledge from pre-training. Fine-tuning on Steam reviews would teach it to *write like a reviewer*, not to reason about your taste. RAG grounds it in specific, relevant player quotes at inference time, which is both more accurate and easier to update as your library grows.

### Dataset coverage and management

All controls live in **Settings → AI Dataset**:

| Section | What it shows / does |
|---|---|
| **Coverage stats** | Total reviews, library games covered vs total, training pairs ready |
| **Pull from library** | Incremental pull — only new games fetched; progress bar + per-game log |
| **Cancel** | Stop button appears during a pull; respects game boundaries cleanly |
| **Expand to popular games** | Adds reviews for top-rated IGDB games outside your catalog |
| **Semantic Search (RAG)** | Trigger embedding generation; shows progress and completion status |
| **Search coverage** | Check whether a specific game is in the dataset |
| **Export** | Download training pairs as JSONL in Alpaca or ShareGPT format |
| **Model status** | Whether the configured Ollama model is downloaded and ready |

### If you still want to fine-tune (optional, advanced)

Fine-tuning makes sense if you want to change the model's *output style* or *instruction-following behaviour* — not to add gaming knowledge. You'd need human-written `(player profile → explanation)` pairs, not Steam reviews. Collect 200–500 examples in a tool like [LabelStudio](https://labelstud.io/), then:

```bash
# Export training pairs from the app
GET /api/dataset/export?format=alpaca

# Fine-tune with unsloth (requires GPU ≥ 12 GB VRAM)
pip install unsloth
python llm-training/train_lora.py \
  --dataset nextgame_training_alpaca_YYYYMMDD.jsonl \
  --model unsloth/mistral-7b-v0.3-bnb-4bit \
  --output ./gaming-lora-adapter

# Convert and load into Ollama
bash llm-training/convert_to_gguf.sh ./gaming-lora-adapter
ollama create nextgame -f llm-training/Modelfile

# Switch the app to your fine-tuned model
OLLAMA_MODEL=nextgame   # in .env
```

---

## Prerequisites

| Tool | Version | Notes |
|---|---|---|
| Docker + Docker Compose | v2+ | required for all services |
| Node.js | 20+ | only needed for local frontend dev |
| Python | 3.12+ | only needed for local backend dev |

---

## Quick Start (Docker Compose — recommended)

### 1. Clone and configure

```bash
git clone <repo-url> next-game
cd next-game
cp .env.example .env
```

Edit `.env` and fill in your credentials (see [Environment Variables](#environment-variables) below).

### 2. Start all services

```bash
docker compose up -d
```

This starts: PostgreSQL · Redis · Ollama · FastAPI backend · Next.js frontend. If you’ve pulled code changes and want the latest app in the containers, use `docker compose up -d --build` (same command, rebuilds images when needed).

### 3. Pull the LLM model

```bash
docker compose exec ollama ollama pull openhermes
```

`openhermes` is the recommended model — fine-tuned on 900k instruction examples, it follows system prompts strictly and avoids fabricating game facts. While it downloads (~4.4 GB), the app uses `mistral:7b` as a fallback if already present.

```bash
# Check download progress
docker compose exec ollama ollama list
```

### 4. Open the app

Visit [http://localhost:3000](http://localhost:3000) and sign in with Steam.

On first login, your Steam library syncs automatically in the background. IGDB and HowLongToBeat enrichment runs as a background task after sync completes.

### 5. Populate the Discover catalog (recommended)

The **Discover** tab shows game recommendations from outside your library. To populate it:

```bash
# Ingest top 5000 games from IGDB (one-time, ~2 min)
docker compose exec celery celery -A tasks.celery_app call tasks.sync_tasks.ingest_catalog_task

# Enrich with HLTB times (runs automatically hourly, or trigger manually)
docker compose exec celery celery -A tasks.celery_app call tasks.sync_tasks.enrich_hltb_task --kwargs='{"batch_size": 500}'
```

**Note**: HLTB enrichment is slow (~1-2 seconds per game). A batch of 500 games takes 10-15 minutes. The hourly scheduled task processes 100 games at a time.

### 6. Build the AI dataset (optional but recommended)

1. Go to **Settings → AI Dataset**
2. Click **Pull Library** — fetches up to 25 reviews per game (incremental, skips already-covered games)
3. Click **Generate Embeddings** under *Semantic Search (RAG)* — takes ~30 seconds
4. AI explanations on the Recommendations page are now grounded in real, taste-matched player reviews

---

## Local Development

### Recommended: Hybrid mode (fast iteration)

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
|---|---|---|
| **Local dev** (recommended) | `npm run dev` in `frontend/` | Actively coding — instant hot reload |
| **Full Docker** | `docker compose up -d` | Testing production build, deploying, or need exact prod replica |

#### Troubleshooting local dev

- **401 Unauthorized** 
  - Delete `frontend/.env.local` if it exists — it overrides the root `.env` and causes auth mismatches
  - The `npm run dev` script loads from the root `.env` automatically
  - **After fixing**: Clear your browser cookies (`ng_session`) and log in again to get your real username
- **Changes not showing?** Hard refresh: `Ctrl+Shift+R` (or `Cmd+Shift+R` on Mac)
- **Build errors?** Clear Next.js cache: `rm -rf frontend/.next` then restart `npm run dev`
- **Port conflict?** Stop the Docker frontend first: `docker compose stop frontend`
- **Switching between Docker and local?** Clear your browser cookies (`ng_session`) and log in again

---

## Local Development (fully local, no Docker)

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

## Environment Variables

Copy `.env.example` to `.env`. **Never commit `.env` — it is git-ignored.**

| Variable | Required | Description |
|---|---|---|
| `STEAM_API_KEY` | ✅ | Steam Web API key — [steamcommunity.com/dev/apikey](https://steamcommunity.com/dev/apikey) |
| `STEAM_USER_ID` | ✅ | Your 64-bit SteamID — [steamid.io](https://steamid.io) |
| `IGDB_CLIENT_ID` | ✅ | Twitch developer client ID — [dev.twitch.tv/console](https://dev.twitch.tv/console/apps) |
| `IGDB_CLIENT_SECRET` | ✅ | Twitch developer client secret |
| `AUTH_SECRET` | ✅ | Random 32+ char secret for session JWTs: `openssl rand -hex 32` |
| `API_SECRET_KEY` | ✅ | Shared secret between Next.js server and FastAPI: `openssl rand -hex 32` |
| `NEXTAUTH_URL` | ✅ | Public frontend URL (e.g. `http://localhost:3000`) |
| `BACKEND_URL` | ✅ | Server-side URL to FastAPI (e.g. `http://backend:8000` in Docker, `http://localhost:8000` locally) |
| `DATABASE_URL` | ✅ | PostgreSQL connection string |
| `REDIS_URL` | ✅ | Redis connection string |
| `OLLAMA_BASE_URL` | — | Ollama host (default: `http://localhost:11434`; use `http://ollama:11434` in Docker) |
| `OLLAMA_MODEL` | — | Model to use (default: `openhermes`; falls back to `mistral:7b` if not downloaded) |

> **IGDB OAuth redirect URL:** When registering on [dev.twitch.tv](https://dev.twitch.tv/console/apps), set the OAuth Redirect URL to `http://localhost:3000` (or your production URL). The app uses client credentials flow — no user redirect is actually performed, but Twitch requires a valid URL.

---

## Project Structure

```
next-game/
├── frontend/                       # Next.js 15 (App Router)
│   ├── app/
│   │   ├── (auth)/login/           # Steam OpenID login
│   │   ├── library/                # Game grid with virtual scrolling + filters
│   │   ├── recommendations/        # Backlog picks + AI explanations + mood search
│   │   ├── stats/                  # Library statistics dashboard
│   │   ├── chat/                   # AI gaming assistant with persistent sessions
│   │   ├── settings/               # Profile, hidden games, categories,
│   │   │                           #   performance panel, AI dataset + RAG
│   │   └── api/
│   │       ├── proxy/[...path]/    # Server-side proxy to FastAPI
│   │       ├── auth/steam/         # Steam OpenID login + callback
│   │       └── session/            # Session reader
│   ├── components/
│   │   ├── GameCard.tsx            # Virtual-scroll game card with favorites + hide
│   │   ├── GameDetailModal.tsx     # Full game detail sheet
│   │   ├── FilterBar.tsx           # Status tabs + search + favorites filter
│   │   ├── RecommendationCard.tsx  # Rec card: match %, HLTB (Story/Extra/100%),
│   │   │                           #   IGDB score, AI insight with RAG
│   │   ├── SimpleMarkdown.tsx      # Lightweight markdown renderer (no dependencies)
│   │   ├── StatsOverview.tsx       # Stats page sections
│   │   ├── NavBar.tsx              # Top nav with user dropdown
│   │   └── PerformancePanel.tsx    # Live Web Vitals + API timing dashboard
│   └── lib/
│       ├── api.ts                  # All API client functions (calls /api/proxy)
│       ├── session.ts              # Module-level session singleton
│       └── statuses.ts             # Status config + localStorage persistence
│
├── backend/                        # FastAPI (Python 3.12)
│   ├── api/
│   │   ├── library.py              # Library CRUD + Steam sync + enrichment trigger
│   │   ├── recommendations.py      # Rec endpoints + background refresh pipeline
│   │   ├── stats.py                # SQL-aggregated stats with Redis cache
│   │   ├── llm_router.py           # Chat + mood search with library-aware prompts
│   │   ├── chat_sessions.py        # Persistent chat session CRUD
│   │   ├── dataset.py              # Review pull, embed trigger, RAG status, export
│   │   ├── igdb.py                 # IGDB enrichment
│   │   ├── hltb.py                 # HowLongToBeat enrichment
│   │   └── users.py                # User management
│   ├── recommender/
│   │   ├── content_model.py        # TF-IDF vectoriser + cosine similarity
│   │   │                           #   supports include_only_ids (backlog filter)
│   │   ├── als_model.py            # Implicit ALS (for future multi-user use)
│   │   └── hybrid.py               # Seed selection, candidate pool, scoring
│   ├── services/
│   │   ├── steam_reviews.py        # Steam reviews fetcher + training pair builder
│   │   ├── embeddings.py           # sentence-transformers wrapper (all-MiniLM-L6-v2)
│   │   └── rag.py                  # Taste-profile query builder + cosine retrieval
│   ├── llm/
│   │   └── ollama_client.py        # Prompt templates; _resolve_model() for fallback
│   ├── alembic/versions/           # Database migrations (0001–0006)
│   ├── models.py                   # SQLAlchemy ORM (User, Game, UserGame,
│   │                               #   Recommendation, ChatSession, GameReview)
│   ├── schemas.py                  # Pydantic request/response models
│   ├── config.py                   # Settings from environment
│   └── main.py                     # FastAPI app + middleware + router registration
│
├── llm-training/                   # Optional LLM fine-tuning pipeline
│   ├── train_lora.py               # LoRA fine-tune with unsloth
│   ├── convert_to_gguf.sh          # Merge adapter → GGUF → Q4_K_M
│   └── Modelfile                   # Ollama model definition
│
├── docker-compose.yml
├── .env.example
└── .gitignore
```

---

## Database Schema

| Table | Purpose |
|---|---|
| `users` | Steam account (id, steam_id, display_name, avatar) |
| `games` | Game catalog with IGDB + HLTB enrichment (hltb_main, hltb_extra, hltb_completionist) |
| `user_games` | Per-user library entry (playtime, status, personal_rating, is_favorite, hidden) |
| `recommendations` | Generated recommendations with scores + cached AI explanation text |
| `chat_sessions` | Persistent AI chat sessions (messages stored as JSON text) |
| `game_reviews` | Steam community reviews — training_input/output + embedding (BYTEA, 384-dim) |

Migrations live in `backend/alembic/versions/` and run automatically on container startup via `entrypoint.sh`.

---

## Testing

The project follows a **Test-Driven Development** workflow with tests at every layer. The goal is ≥ 80% meaningful coverage — tests verify real behaviour, not just that code runs.

### Test pyramid

```
E2E + BDD (Playwright + Gherkin)          ~15%  — full user flows, accessibility
Integration (pytest API · Next.js routes)  ~25%  — HTTP contracts, DB interactions
Unit (Vitest · React Testing Library · pytest)  ~60%  — pure logic, components, schemas
```

### Directory layout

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

### Running tests

#### Frontend

```bash
cd frontend

npm test                  # unit + integration (single run)
npm run test:watch        # watch mode — re-runs on save (TDD inner loop)
npm run test:coverage     # with coverage report (must hit 80% gates)
npm run test:e2e          # Playwright E2E (requires app running)
npm run test:e2e:headed   # E2E with browser visible
npm run test:e2e:ui       # Playwright UI mode (interactive)
npm run test:a11y         # axe-core WCAG 2.1 AA accessibility scans only
npm run test:new MyComponent  # scaffold a failing test file (TDD red phase)
```

> E2E tests expect `http://localhost:3000` to be running. Start the app first with `npm run dev` or `npm run start`.

#### Backend

Make sure the virtual environment is active before running tests (see [Backend setup](#backend) above). If you haven't set it up yet:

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

No running database required — tests use an **in-memory SQLite** database with `StaticPool`, so the full suite runs in seconds without Docker.

### Tools

| Layer | Frontend | Backend |
|---|---|---|
| Unit runner | Vitest | pytest |
| Component tests | @testing-library/react | — |
| API mocking | msw (Mock Service Worker) | respx |
| E2E / browser | Playwright | — |
| BDD / Gherkin | feature files + Playwright | pytest-bdd |
| Accessibility | @axe-core/playwright | — |
| Coverage | v8 (via Vitest) | pytest-cov |
| Cross-browser CI | BrowserStack (weekly, via GitHub Actions) | — |

### BDD feature files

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

### Accessibility

Every page is audited with `@axe-core/playwright` for WCAG 2.1 AA compliance as part of the E2E suite:

- All interactive elements have accessible names
- Status tabs use `role="tablist"` + `aria-selected`
- Keyboard navigation: Tab → Enter to open modal → Escape to close
- Color contrast on status badges and match percentage chips

Run accessibility tests in isolation:

```bash
cd frontend && npm run test:a11y
```

### CI pipeline

GitHub Actions runs on every push and PR (`.github/workflows/test.yml`):

| Job | Trigger | What runs |
|---|---|---|
| `frontend-unit` | every push | Vitest + coverage gate |
| `backend-unit` | every push | pytest + coverage gate |
| `e2e` | after unit jobs pass | Playwright Chromium |
| `accessibility` | after frontend-unit | axe-core scans |
| `browserstack` | weekly schedule + manual dispatch | Chrome, Safari, Firefox, Edge, iOS, Android |

### TDD workflow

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

## Development Notes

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
POST /api/dataset/embed                     # generate embeddings for all reviews
GET  /api/dataset/embed-status              # embedding job progress
GET  /api/dataset/search?q=<game name>      # check game coverage
GET  /api/dataset/export?format=alpaca      # download training JSONL
```
