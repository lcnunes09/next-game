# Architecture Overview

This document describes the technical architecture of NextGame, including system design, data flow, and key architectural decisions.

---

## System Architecture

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
│  ├── services/embeddings.py  client for the embedder service    │
│  └── services/rag.py         taste-profile retrieval            │
└──────────────────┬──────────────────────────────────────────────┘
        ┌──────────┼──────────┐
        ▼          ▼          ▼
   PostgreSQL    Redis     Ollama
   (primary DB)  (cache)   (local LLM)
```

---

## Request Flow

### Authentication Flow

1. User clicks "Sign in with Steam" → redirected to Steam OpenID
2. Steam redirects back to `/api/auth/steam/callback`
3. Backend verifies Steam response, creates/updates user in DB
4. JWT signed with `AUTH_SECRET` stored in `ng_session` cookie
5. Next.js proxy (`proxy.ts`) protects all routes except `/login`
6. Every API call from browser → `/api/proxy/[...path]` (server-side)
7. Proxy reads session, injects `Authorization: Bearer ${API_SECRET_KEY}`
8. FastAPI validates Bearer token via `verify_api_key` dependency

### Data Flow

```
Browser → Next.js Server Component
  ↓
getSession() (cached module-level singleton)
  ↓
apiFetch() in lib/api.ts
  ↓
/api/proxy/[...path] route (Next.js server)
  ↓
FastAPI endpoint (with verify_api_key)
  ↓
PostgreSQL / Redis / Ollama
```

---

## Key Architectural Decisions

| Decision | Rationale |
|----------|-----------|
| **Backlog-first recommendations** | The game catalog only contains the user's own Steam library. Recommending "new games to buy" is out of scope; surfacing hidden gems *already owned* is far more useful. |
| **RAG over fine-tuning** | Feeding semantically retrieved reviews into the prompt is more accurate and maintainable than fine-tuning — the base model already knows games well, so grounding it in real player quotes is the right tool. |
| **Server-side Next.js proxy** | `API_SECRET_KEY` never reaches the browser. All FastAPI calls go through `/api/proxy/[...path]`. |
| **Module-level `getSession()` singleton** | Prevents repeated JWT decodes on every server component render. Cached for the duration of the request. |
| **SQL aggregation for stats** | Stats endpoint runs a single aggregated query rather than loading all games into Python. Results are Redis-cached (5 min TTL). |
| **FastAPI `BackgroundTasks` for enrichment** | Keeps sync and recommendation refresh non-blocking without needing a separate Celery worker for short jobs. |
| **`localStorage` + DB for chat sessions** | Chat is usable offline immediately; a background sync to PostgreSQL gives true persistence across devices and cache clears. |
| **`@tanstack/react-virtual`** | Virtual scrolling for the game grid — only renders visible cards, keeping the DOM lean regardless of library size. |

---

## Recommendation Engine

### Algorithm Flow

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

### Why Content-Based (TF-IDF)?

**Why not ALS (collaborative filtering)?**
- ALS needs multiple users sharing a catalog
- With a single user and a fixed owned library, content-based similarity on your own taste profile is more accurate and immediately interpretable
- TF-IDF on IGDB metadata (genres, themes, game modes) captures what makes games similar

### Seed Selection

Seeds are games that represent your taste:
- Any game with ≥ 30 minutes of playtime
- Any game rated ≥ 6★ (even if abandoned)

This ensures that even games you didn't finish but enjoyed still influence recommendations.

---

## AI Dataset & RAG Pipeline

### Overview

The dataset pipeline collects Steam community reviews, converts them into semantic vectors, and uses **Retrieval-Augmented Generation (RAG)** to ground AI explanations in real player opinions matched to your taste — not generic summaries.

### Pipeline Flow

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
|----------|--------------|----------|
| **RAG** (what we use) | Retrieves real evidence at query time, injects into prompt | Personalisation, factual grounding, no GPU needed |
| **LoRA fine-tuning** | Bakes new behaviour into model weights | Changing output format/style, very narrow domains |
| Fine-tuning on Steam reviews | Teaches model to write like a reviewer | ❌ Wrong objective — already knows games |

The base `openhermes` model already has extensive gaming knowledge from pre-training. Fine-tuning on Steam reviews would teach it to *write like a reviewer*, not to reason about your taste. RAG grounds it in specific, relevant player quotes at inference time, which is both more accurate and easier to update as your library grows.

---

## Database Schema

### Core Tables

| Table | Purpose | Key Columns |
|-------|---------|-------------|
| `users` | Steam account info | `steam_id`, `display_name`, `avatar_url`, `last_sync_at` |
| `games` | Game catalog with IGDB + HLTB enrichment | `steam_appid`, `igdb_id`, `name`, `genres`, `themes`, `game_modes`, `hltb_main`, `hltb_extra`, `hltb_completionist` |
| `user_games` | Per-user library entry | `user_id`, `game_id`, `playtime_minutes`, `status`, `personal_rating`, `is_favorite`, `hidden`, `status_locked` |
| `recommendations` | Generated recommendations | `user_id`, `game_id`, `score`, `content_score`, `explanation_text` |
| `chat_sessions` | Persistent AI chat sessions | `id` (UUID), `user_id`, `title`, `messages` (JSON text) |
| `game_reviews` | Steam community reviews | `steam_appid`, `review_text`, `voted_up`, `embedding` (BYTEA, 384-dim), `source` (`library`\|`expanded`) |

### Important Fields

**`user_games.status`**
- Values: `backlog | playing | played | paused | abandoned`
- `backlog`, `playing`, `played` are auto-assigned by sync
- `paused`, `abandoned` are user-set and protected by `status_locked = True`
- Sync will not override locked statuses

**`games.steam_appid`**
- Nullable to support catalog-only games (from IGDB, not in Steam)
- Prepares for future multi-platform support (Xbox, PlayStation)

**`game_reviews.embedding`**
- Raw `float32` bytes (384 dimensions)
- Use `vec_to_bytes()` / `bytes_to_vec()` from `services/embeddings.py`

---

## Background Jobs

### FastAPI BackgroundTasks

Used for short, non-blocking jobs:
- IGDB enrichment after sync
- HLTB enrichment after sync
- Recommendation refresh

### Celery Workers

Used for long-running or scheduled jobs:
- `sync_library_task` — Steam library sync
- `enrich_igdb_task` — IGDB metadata for unenriched games
- `enrich_hltb_task` — HowLongToBeat times for unenriched games
- `retrain_models_task` — rebuild TF-IDF content model
- `refresh_recommendations_task` — generate and save fresh recs
- `ingest_catalog_task` — populate discover catalog from IGDB

### Celery Beat (Scheduler)

Periodic tasks:
- HLTB enrichment (hourly, 100 games per batch)
- Model retraining (daily)
- Recommendation refresh (daily)

---

## Security

### Authentication

- Steam OpenID for user authentication
- JWT tokens signed with `AUTH_SECRET` (32+ char random secret)
- Tokens stored in `ng_session` HTTP-only cookie
- Next.js proxy validates JWT on every request

### API Security

- `API_SECRET_KEY` shared between Next.js server and FastAPI
- Never exposed to browser — only used server-to-server
- All FastAPI routes require Bearer token via `verify_api_key` dependency

### Data Privacy

- Single-user application — no multi-user data sharing
- All data stored locally (PostgreSQL, Redis)
- No external data transmission except API calls to Steam/IGDB
- Steam profile must be public for initial sync only

---

## Performance Optimizations

### Frontend

- **Virtual scrolling** (`@tanstack/react-virtual`) — only renders visible game cards
- **Client-side filtering** — instant search with no backend calls
- **Module-level session cache** — prevents repeated JWT decodes
- **Redis caching** — stats endpoint cached for 5 minutes

### Backend

- **SQL aggregation** — stats computed in database, not Python
- **Batch processing** — IGDB/HLTB enrichment in batches of 500
- **Background tasks** — sync and enrichment don't block API responses
- **Model serialization** — TF-IDF model saved to disk, loaded once

### Database

- **Indexes** on frequently queried columns (`steam_id`, `igdb_id`, `user_id`, `game_id`)
- **Eager loading** with `joinedload()` to avoid N+1 queries
- **Redis cache** for expensive queries (stats, model status)

---

## Deployment Considerations

### Docker Compose (Recommended)

- All services defined in `docker-compose.yml`
- Persistent volumes for PostgreSQL, Redis, Ollama models
- Health checks for all services
- Automatic migration on backend startup

### Environment Variables

See `.env.example` for full list. Critical ones:
- `STEAM_API_KEY` — Steam integration (the user's own SteamID comes from the signed-in account, not config)
- `IGDB_CLIENT_ID`, `IGDB_CLIENT_SECRET` — IGDB metadata
- `AUTH_SECRET`, `API_SECRET_KEY` — security secrets
- `BACKEND_URL` — server-side URL to FastAPI (never exposed to browser)

### Scaling Considerations

Current design is single-user, single-machine:
- PostgreSQL can handle 100k+ games easily
- Redis used for caching and job queues
- Ollama runs on CPU by default (GPU optional for faster inference — opt in
  via `docker-compose.gpu.yml`, see `.env.example`)
- TF-IDF model fits in memory (~10 MB for 5k games)

For multi-user:
- Add user isolation in all queries
- Implement proper authentication (not just Steam OpenID)
- Scale Celery workers horizontally
- Consider collaborative filtering (ALS) for cross-user recommendations

---

## Tech Stack Details

### Frontend

- **Next.js 15** — App Router, server components, server actions
- **React 19** — with hooks (useState, useEffect, useMemo, useCallback)
- **TypeScript** — strict mode, no `any`
- **Tailwind CSS** — utility-first styling
- **Radix UI** — accessible primitives (Dialog, Select, Tabs, Tooltip)
- **Framer Motion** — animations
- **@tanstack/react-virtual** — virtual scrolling

### Backend

- **FastAPI** — async Python web framework
- **SQLAlchemy 2** — ORM with async support
- **Alembic** — database migrations
- **Pydantic v2** — request/response validation
- **Celery 5** — distributed task queue
- **Redis 7** — cache and message broker

### ML/AI

- **Ollama** — local LLM inference (`openhermes` or `mistral:7b`)
- **sentence-transformers** — embedding model (`all-MiniLM-L6-v2`), baked into the backend image at build time and loaded offline (no Hugging Face Hub calls at runtime; see `specs/model-lifecycle.md`). It runs in the `embedder` service (see below), not in the API or Celery processes
- **scikit-learn** — TF-IDF vectorization and cosine similarity
- **implicit** — ALS collaborative filtering (unused in prod)

### Infrastructure

- **PostgreSQL 16** — primary database
- **Redis 7** — cache and Celery broker
- **Docker Compose** — orchestration
- **Husky** — pre-commit/pre-push hooks
- **GitHub Actions** — CI/CD

---

## Further Reading

- [Development Guide](development.md) — local setup and workflows
- [Testing Guide](testing.md) — running and writing tests
- [Project Structure](project-structure.md) — file organization
- [API Documentation](api.md) — backend endpoints

---

## Embedding service

The embedding model needs about 0.5 GB of memory once PyTorch is loaded, and
most of that is PyTorch itself, not the model's weights. When every API worker
and Celery process loaded its own copy, an idle app held several gigabytes.
Now one service owns it:

```
backend (4 workers) ─┐
celery (2)           ├─ POST /embed ─▶ embedder (small web process)
celery-sync (1)      ┘                   └─ model process: starts on the first
                                            request, exits when idle
```

- `services/embeddings.py` keeps its public functions (`embed_text`,
  `embed_batch`). With `EMBEDDER_URL` set (Compose does this) they call the
  service and the calling process never imports PyTorch. With it unset (running
  scripts or tests outside Docker) the model loads inside the process.
- `services/embedder_service.py` is the web process. It starts
  `services/embedder_worker.py` as a child process on the first request and
  stops it after `NG_EMBEDDER_IDLE_SECONDS` (600 by default) without use.
  Ending the process is what returns the memory; unloading the model inside a
  running process frees very little.
- The first request after an idle period waits a few seconds while the model
  loads. Later ones are as fast as before, plus a local network hop.
- `/embed` needs the same `API_SECRET_KEY` as the rest of the app, and the
  service is not published outside the Compose network.
- If the service is down, embedding calls raise `EmbeddingModelUnavailable`, so
  the places that already fall back when embeddings are missing fall back the
  same way. The backend's `/health` never calls the service.

To see the saving on your own machine, run
`python tools/measure_embedder_memory.py` where the model is installed (see
[testing.md](testing.md)).
