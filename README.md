# NextGame

A personal gaming companion that connects to your Steam library, enriches every game with rich metadata, tracks completion times and achievement progress, and uses a local ML + LLM pipeline to recommend what to play next.

**Tech stack:** Next.js 15 · FastAPI · PostgreSQL · Redis · Celery · Ollama · Implicit ALS · Docker Compose

---

## Features

- **Steam Library Sync** — imports your full game library, playtime and achievement stats via the Steam Web API
- **IGDB Enrichment** — tags every game with genres, themes, game modes (single/multiplayer), developer, and IGDB rating
- **HowLongToBeat** — fetches main-story, completionist and 100% completion times
- **Recommendation Engine** — hybrid ALS (on playtime) + content-based (on IGDB tags) model, retrained weekly
- **AI Explanations** — local LLM explains *why* a game suits your taste for each recommendation
- **Mood Search** — ask the AI for games in natural language ("something relaxing like Stardew Valley")
- **Gaming Chat** — full conversational AI assistant for game trivia, comparisons and advice
- **Dark gaming UI** — purple/neon-green theme, Orbitron font, Framer Motion animations

---

## Prerequisites

| Tool | Version | Notes |
|---|---|---|
| Docker + Docker Compose | v2+ | for Postgres, Redis, Ollama |
| Node.js | 20+ | frontend dev server |
| Python | 3.12+ | backend (or skip — Docker handles it) |
| Ollama | latest | local LLM runtime |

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

This starts: PostgreSQL · Redis · Ollama · FastAPI backend · Celery worker · Next.js frontend.

### 3. Pull an LLM model

```bash
# Connect to the Ollama container and pull the model
docker compose exec ollama ollama pull mistral:7b
```

### 4. Open the app

Visit [http://localhost:3000](http://localhost:3000) and sign in with Steam.

On first login, your Steam library will sync automatically in the background.

---

## Local Development (without Docker)

### Backend

```bash
cd backend

# Create a virtual environment
python -m venv .venv && source .venv/bin/activate  # Windows: .venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt

# Run database migrations (Postgres must be running)
alembic upgrade head

# Start FastAPI
uvicorn main:app --reload --port 8000

# In a separate terminal — start Celery worker
celery -A tasks.celery_app worker --loglevel=info

# In a third terminal — start Celery beat scheduler (optional)
celery -A tasks.celery_app beat --loglevel=info
```

### Frontend

```bash
cd frontend
npm install
npm run dev        # http://localhost:3000
```

### Ollama (local)

```bash
# Install from https://ollama.com/download then:
ollama pull mistral:7b
# Ollama listens on http://localhost:11434 by default
```

---

## Environment Variables

Copy `.env.example` to `.env` and fill in each value. **Never commit `.env` — it is git-ignored.**

| Variable | Required | Description |
|---|---|---|
| `STEAM_API_KEY` | ✅ | Steam Web API key from [steamcommunity.com/dev/apikey](https://steamcommunity.com/dev/apikey) |
| `STEAM_USER_ID` | ✅ | Your 64-bit SteamID (find at [steamid.io](https://steamid.io)) |
| `IGDB_CLIENT_ID` | ✅ | Twitch developer client ID from [dev.twitch.tv/console](https://dev.twitch.tv/console/apps) |
| `IGDB_CLIENT_SECRET` | ✅ | Twitch developer client secret |
| `AUTH_SECRET` | ✅ | Random 32+ char secret for session JWTs (`openssl rand -hex 32`) |
| `API_SECRET_KEY` | ✅ | Shared secret between Next.js server and FastAPI (`openssl rand -hex 32`) |
| `NEXTAUTH_URL` | ✅ | Public URL of the frontend (e.g. `http://localhost:3000`) |
| `BACKEND_URL` | ✅ | Server-side URL to reach FastAPI (e.g. `http://localhost:8000` or `http://backend:8000` in Docker) |
| `DATABASE_URL` | ✅ | PostgreSQL connection string |
| `REDIS_URL` | ✅ | Redis connection string |
| `OLLAMA_BASE_URL` | — | Ollama host (default: `http://localhost:11434`) |
| `OLLAMA_MODEL` | — | Model to use (default: `mistral:7b`) |

### Security model

- **`.env` is git-ignored** — secrets never enter version control.
- **No `NEXT_PUBLIC_` prefix on secrets** — only `NEXT_PUBLIC_` variables are included in the browser bundle. All secrets (`STEAM_API_KEY`, `API_SECRET_KEY`, `AUTH_SECRET`, `BACKEND_URL`, etc.) use plain names so Next.js keeps them server-side only.
- **All browser→FastAPI traffic goes through an authenticated Next.js proxy** (`/api/proxy/[...path]`) — the FastAPI API key is injected server-side; the browser never sees it.
- **Session cookies are `httpOnly` and `SameSite=lax`** — not accessible from JavaScript.

---

## Project Structure

```
next-game/
├── frontend/                     # Next.js 15 (App Router)
│   ├── app/
│   │   ├── (auth)/login/         # Steam OpenID login page
│   │   ├── library/              # Game grid with filters
│   │   ├── recommendations/      # ML recommendations + AI explanations
│   │   ├── stats/                # Library statistics
│   │   ├── chat/                 # AI gaming assistant
│   │   └── api/
│   │       ├── proxy/[...path]/  # Server-side proxy to FastAPI (keeps secrets safe)
│   │       ├── auth/steam/       # Steam OpenID login + callback routes
│   │       └── session/          # Session reader endpoint
│   ├── components/               # UI components
│   ├── lib/
│   │   ├── api.ts                # API client (calls /api/proxy, not FastAPI directly)
│   │   └── auth.ts               # JWT session helpers (server-side only)
│   └── middleware.ts             # Auth guard for protected routes
│
├── backend/                      # FastAPI (Python 3.12)
│   ├── api/
│   │   ├── steam.py              # Steam Web API client
│   │   ├── igdb.py               # IGDB enrichment
│   │   ├── hltb.py               # HowLongToBeat scraper
│   │   ├── library.py            # Library CRUD
│   │   ├── recommendations.py    # Recommendation endpoints
│   │   ├── llm_router.py         # Ollama chat + mood search
│   │   └── stats.py              # Library statistics
│   ├── recommender/
│   │   ├── als_model.py          # Implicit ALS (collaborative filtering)
│   │   ├── content_model.py      # TF-IDF cosine similarity (content-based)
│   │   └── hybrid.py             # 70/30 hybrid scoring + DB persistence
│   ├── llm/
│   │   └── ollama_client.py      # Ollama prompt templates
│   ├── tasks/
│   │   ├── celery_app.py         # Celery + beat schedule
│   │   └── sync_tasks.py         # Async jobs: sync, enrich, retrain, recommend
│   ├── alembic/                  # Database migrations
│   ├── models.py                 # SQLAlchemy ORM models
│   └── main.py                   # FastAPI app entry point
│
├── llm-training/                 # Optional: fine-tune your own gaming LLM
│   ├── prepare_dataset.py        # Scrapes IGDB + seed QA pairs → JSONL
│   ├── train_lora.py             # LoRA fine-tune with unsloth (needs GPU)
│   ├── convert_to_gguf.sh        # Merge adapter → GGUF → quantize Q4_K_M
│   └── Modelfile                 # Ollama model definition
│
├── docker-compose.yml
├── .env.example                  # Template — copy to .env and fill in secrets
└── .gitignore
```

---

## LLM Fine-Tuning (optional)

Out of the box, NextGame uses `mistral:7b` (or any Ollama model) as the AI assistant with a gaming-expert system prompt. You can optionally fine-tune it on gaming data for better domain knowledge.

### Step 1 — Prepare dataset

```bash
cd llm-training
pip install -r requirements.txt

python prepare_dataset.py \
  --igdb-client-id $IGDB_CLIENT_ID \
  --igdb-secret $IGDB_CLIENT_SECRET \
  --output dataset/gaming_instructions.jsonl
```

This scrapes ~2,000 game summaries from IGDB and combines them with hand-crafted instruction pairs.

### Step 2 — Fine-tune (requires NVIDIA GPU ≥ 12 GB VRAM)

```bash
python train_lora.py \
  --model mistralai/Mistral-7B-Instruct-v0.2 \
  --dataset dataset/gaming_instructions.jsonl \
  --output ./gaming-lora-adapter \
  --epochs 3 \
  --save-gguf
```

Training time: ~2–4 hours on an RTX 3090/4090.

### Step 3 — Import into Ollama

```bash
# If train_lora.py --save-gguf was used, the GGUF is already in gaming-lora-adapter/gguf/
# Otherwise run convert_to_gguf.sh (requires llama.cpp installed)

ollama create nextgame -f Modelfile
```

Then set `OLLAMA_MODEL=nextgame` in your `.env`.

---

## How the recommendation engine works

```
Steam playtime data ──► Implicit ALS ──────────────────────┐
                         (collaborative filtering)          │
                                                            ├──► Hybrid score (70/30)
IGDB genres + themes ──► TF-IDF cosine similarity ──────────┘
                         (content-based)

Top N games ──► Ollama LLM ──► "Why you'd like this" explanation
```

- **ALS** — treats playtime as implicit feedback (more time = stronger preference). Finds latent taste dimensions shared across your library.
- **Content-based** — builds a TF-IDF vector from each game's genres/themes/modes. Averages your top-played games to create a "taste profile" and finds the most similar unplayed games.
- **Cold start** — if you have fewer than 5 games with significant playtime, the engine falls back to pure content-based filtering.
- Models are retrained weekly via Celery beat and refreshed on every library sync.

---

## Development notes

- **Database migrations:** `cd backend && alembic upgrade head`
- **Generate new migration:** `alembic revision --autogenerate -m "description"`
- **Run tests:** *(add pytest coverage as the project grows)*
- **Reset recommendations:** `POST /api/recommendations/{steam_id}/refresh`
- **Manual IGDB enrichment:** `POST /internal/igdb/enrich-all` (requires `API_SECRET_KEY` header)
