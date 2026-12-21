# Project Structure

This document describes the file organization and key directories in the NextGame codebase.

---

## Repository Layout

```
next-game/
├── frontend/                       # Next.js 15 (App Router)
├── backend/                        # FastAPI (Python 3.12)
├── llm-training/                   # Optional LoRA fine-tuning scripts
├── specs/                          # Feature specifications
├── docs/                           # Technical documentation
├── docker-compose.yml              # Service orchestration
├── .env.example                    # Environment variable template
└── .gitignore
```

---

## Frontend Structure

```
frontend/
├── app/
│   ├── (auth)/login/               # Steam OpenID login
│   ├── library/                    # Game grid with virtual scrolling + filters
│   ├── recommendations/            # Backlog picks + AI explanations + mood search
│   ├── stats/                      # Library statistics dashboard
│   ├── chat/                       # AI gaming assistant with persistent sessions
│   ├── catalog/                    # Discover catalog (external games)
│   ├── settings/                   # Profile, hidden games, categories,
│   │                               #   performance panel, AI dataset + RAG
│   └── api/
│       ├── proxy/[...path]/        # Server-side proxy to FastAPI
│       ├── auth/steam/             # Steam OpenID login + callback
│       └── session/                # Session reader
├── components/
│   ├── GameCard.tsx                # Virtual-scroll game card with favorites + hide
│   ├── GameDetailModal.tsx         # Full game detail sheet
│   ├── FilterBar.tsx               # Status tabs + search + favorites filter
│   ├── RecommendationCard.tsx      # Rec card: match %, HLTB, IGDB score, AI insight
│   ├── DiscoverCard.tsx            # Discover catalog card
│   ├── SimpleMarkdown.tsx          # Lightweight markdown renderer
│   ├── StatsOverview.tsx           # Stats page sections
│   ├── NavBar.tsx                  # Top nav with user dropdown
│   ├── PerformancePanel.tsx        # Live Web Vitals + API timing dashboard
│   ├── MasterDatabaseSection.tsx   # Catalog ingestion UI
│   └── ui/                         # Radix UI primitives (Dialog, Select, etc.)
├── lib/
│   ├── api.ts                      # All API client functions (calls /api/proxy)
│   ├── session.ts                  # Module-level session singleton
│   ├── statuses.ts                 # Status config + localStorage persistence
│   ├── auth.ts                     # Server-side session reader (used in proxy)
│   ├── secret.ts                   # AUTH_SECRET access
│   └── utils.ts                    # Utility functions (cn, formatPlaytime, etc.)
├── types/
│   └── index.ts                    # Shared TypeScript interfaces
├── tests/
│   ├── unit/                       # Component and utility tests
│   ├── integration/                # API route tests
│   └── e2e/                        # Playwright E2E tests
├── public/                         # Static assets
├── proxy.ts                        # Next.js proxy / auth guard (edge)
├── next.config.mjs                 # Next.js configuration
├── tsconfig.json                   # TypeScript configuration
├── vitest.config.ts                # Vitest test configuration
├── playwright.config.ts            # Playwright E2E configuration
└── package.json                    # Dependencies and scripts
```

---

## Backend Structure

```
backend/
├── api/
│   ├── library.py                  # Library CRUD + Steam sync + enrichment trigger
│   ├── recommendations.py          # Rec endpoints + background refresh pipeline
│   ├── stats.py                    # SQL-aggregated stats with Redis cache
│   ├── llm_router.py               # Chat + mood search with library-aware prompts
│   ├── chat_sessions.py            # Persistent chat session CRUD
│   ├── dataset.py                  # Review pull, embed trigger, RAG status, export
│   ├── igdb.py                     # IGDB enrichment
│   ├── hltb.py                     # HowLongToBeat enrichment
│   ├── master_db.py                # Master catalog ingestion endpoints
│   └── users.py                    # User management
├── recommender/
│   ├── content_model.py            # TF-IDF vectoriser + cosine similarity
│   ├── als_model.py                # Implicit ALS (for future multi-user use)
│   └── hybrid.py                   # Seed selection, candidate pool, scoring
├── services/
│   ├── steam_reviews.py            # Steam reviews fetcher + training pair builder
│   ├── embeddings.py               # embed_text/embed_batch: asks the embedder service, or loads all-MiniLM-L6-v2 in-process
│   ├── embedder_service.py         # The embedder service: web process that starts/stops the model process
│   ├── embedder_worker.py          # The model process (one JSON line in, one out)
│   ├── rag.py                      # Taste-profile query builder + cosine retrieval
│   └── igdb_catalog.py             # IGDB catalog ingestion
├── llm/
│   └── ollama_client.py            # Prompt templates; _resolve_model() for fallback
├── tasks/
│   ├── celery_app.py               # Celery application configuration
│   └── sync_tasks.py               # Background tasks (sync, enrichment, etc.)
├── alembic/
│   ├── versions/                   # Database migrations (0001–0008)
│   └── env.py                      # Alembic configuration
├── tests/
│   ├── unit/                       # Unit tests (recommender, services, schemas)
│   ├── integration/                # API integration tests
│   └── features/                   # Gherkin BDD feature files
├── models/                         # Serialized ML models (TF-IDF, etc.)
├── models.py                       # SQLAlchemy ORM (User, Game, UserGame, etc.)
├── schemas.py                      # Pydantic request/response models
├── config.py                       # Settings from environment
├── database.py                     # SQLAlchemy engine + SessionLocal + get_db()
├── main.py                         # FastAPI app + middleware + router registration
├── entrypoint.sh                   # Docker entrypoint (runs migrations)
├── requirements.txt                # Production dependencies
├── requirements-dev.txt            # Development dependencies
└── Dockerfile                      # Backend Docker image
```

---

## Key Files

### Frontend

| File | Purpose |
|------|---------|
| `app/layout.tsx` | Root layout with fonts and metadata |
| `app/page.tsx` | Landing page (redirects to /library if authenticated) |
| `proxy.ts` | Auth guard (protects all routes except /login) |
| `lib/api.ts` | All API calls go through `apiFetch()` → `/api/proxy` |
| `lib/session.ts` | Module-level session singleton (prevents repeated JWT decodes) |
| `lib/statuses.ts` | Status config + Tailwind classes + localStorage persistence |
| `components/GameCard.tsx` | Virtual-scroll game card (used in library) |
| `components/RecommendationCard.tsx` | Recommendation card with AI explanation |
| `components/DiscoverCard.tsx` | Discover catalog card |

### Backend

| File | Purpose |
|------|---------|
| `main.py` | FastAPI app initialization, CORS, API key guard, router registration |
| `models.py` | SQLAlchemy ORM models (User, Game, UserGame, Recommendation, etc.) |
| `schemas.py` | Pydantic request/response schemas |
| `config.py` | Settings from environment (cached with `@lru_cache`) |
| `database.py` | SQLAlchemy engine + SessionLocal + get_db() dependency |
| `recommender/hybrid.py` | Main recommendation logic (seed selection, scoring) |
| `services/rag.py` | RAG pipeline (taste-profile query + cosine retrieval) |
| `llm/ollama_client.py` | Ollama client with prompt templates |
| `tasks/sync_tasks.py` | Celery background tasks |

---

## Configuration Files

| File | Purpose |
|------|---------|
| `.env` | Environment variables (never commit — git-ignored) |
| `.env.example` | Environment variable template |
| `docker-compose.yml` | Service orchestration (frontend, backend, postgres, redis, ollama, celery) |
| `frontend/next.config.mjs` | Next.js configuration |
| `frontend/app/globals.css` | Design tokens (Tailwind v4 `@theme`) and base styles |
| `frontend/tsconfig.json` | TypeScript configuration |
| `frontend/vitest.config.ts` | Vitest test configuration |
| `frontend/playwright.config.ts` | Playwright E2E configuration |
| `backend/alembic.ini` | Alembic migration configuration |

---

## Specs Directory

```
specs/
├── TEMPLATE.md                     # Template for new specs
├── recommendations.md              # Backlog recommendations spec (done)
├── recommendations-outside-library.md  # Discover recommendations spec (done)
└── master-game-database.md         # Catalog ingestion spec (done)
```

Specs are living documents that describe feature requirements, architectural decisions, and implementation phases. See [Development Guide](development.md#spec-driven-development) for more details.

---

## Docs Directory

```
docs/
├── architecture.md                 # System design and data flow
├── development.md                  # Local setup and workflows
├── testing.md                      # Running and writing tests
├── project-structure.md            # This file
└── api.md                          # Backend API endpoints (to be created)
```

---

## Docker Volumes

| Volume | Purpose |
|--------|---------|
| `postgres_data` | PostgreSQL database files |
| `redis_data` | Redis persistence |
| `ollama_data` | Ollama models (~4-7 GB per model) |
| `model_data` | Serialized ML models (TF-IDF, etc.) |

---

## Further Reading

- [Architecture Overview](architecture.md) — System design
- [Development Guide](development.md) — Local setup and workflows
- [Testing Guide](testing.md) — Running and writing tests
