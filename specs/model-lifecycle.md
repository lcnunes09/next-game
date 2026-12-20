# Spec: Model lifecycle (offline startup, on-demand LLM)

> **Status**: `done` — Phases 1–2 shipped (#303, #304); the "waking up" UI note and Phase 3 (embedder memory) remain open
> **Area**: `backend` | `ml` | `infra`
> **Last updated**: 2026-12-20

---

## 1. Problem / motivation

The app runs two models, and both are handled in a way that costs us at
startup or at rest:

1. **The embedding model** (`sentence-transformers/all-MiniLM-L6-v2`, used by
   Discover, mood search, RAG and the hybrid recommender). Every uvicorn
   worker loads it at boot (`main.py` lifespan). `SentenceTransformer(name)`
   asks the Hugging Face Hub for the latest files each time, even when they
   are already on disk. The model cache sits in the container's writable
   layer, so a recreated container downloads it again. When the network is
   slow or down, each of the 4 workers waits on Hub timeouts and retries
   before it serves anything. That is a large part of why the backend takes
   about 2 minutes to report healthy.
2. **The chat LLM** (Ollama, a 7B model, roughly 4 to 5 GB of RAM or VRAM).
   `warm-ollama-frequently` (Celery beat, every 10 minutes) pings the model
   so it never unloads, and `OLLAMA_KEEP_ALIVE=30m` backs that up. The model
   is therefore loaded 24/7, even though chat and mood search are used for a
   few minutes a day.

What should happen instead: the backend starts from files baked into the
image with no network call, and the LLM is loaded only when someone is about
to use it and unloaded when they stop.

---

## 2. Requirements

### Must-have
- [x] Backend startup makes no call to the Hugging Face Hub (Phase 1).
- [x] The embedding model ships inside the backend image, so it survives
      container recreation and works with no network (Phase 1).
- [x] If the model files are missing, the error says exactly how to fix it,
      instead of a generic Hub or `OSError` trace (Phase 1).
- [x] The model name is defined once, in `services/embeddings.py`, and the
      image build reads it from there (Phase 1).
- [x] The LLM is not kept loaded while nobody uses the assistant (Phase 2).
- [x] The first chat or mood search after idle does not pay the full cold
      load on the request path when the UI can see it coming (Phase 2).
- [x] `/health` never depends on the LLM being loaded (Phases 1 and 2).

### Nice-to-have
- [ ] The UI shows "Waking up the assistant…" while the LLM loads (Phase 2).
- [ ] Fewer copies of the embedding model in memory (Phase 3, see open questions).

### Out of scope
- Changing which models we use, or their quality.
- GPU scheduling (stays as `docker-compose.gpu.yml`).
- Auto-restart of an unhealthy backend and the `next-game` CLI (separate work).

---

## 3. Architectural considerations

### Phase 1: how the embedder gets onto disk

| Decision | Option A | Option B | Option C | Chosen | Reason |
|---|---|---|---|---|---|
| Where the model files live | Download at build time into the image (`HF_HOME=/opt/hf-cache`) | Named Docker volume filled on first run | Bind-mount a host folder | A | Deterministic: the image either has the model or the build fails. No first-run download, works offline, nothing to keep in sync. ~90 MB added to an image that already carries ~1 GB of PyTorch. |
| How runtime stays offline | `HF_HUB_OFFLINE=1` env only | `local_files_only=True` in code only | Both | Both | The env var also covers `transformers` internals; the code flag keeps the guarantee if someone runs the backend outside Docker. Defence in depth. |
| Where the model name lives | Duplicated in the Dockerfile | Read from `services/embeddings.py` | | B | One source of truth (DRY). The Dockerfile copies that one file and runs `python embeddings.py --download`. |

`/opt/hf-cache` is outside `/app` on purpose: compose bind-mounts
`./backend` over `/app`, which would hide anything baked there.

### Phase 2: how the LLM comes up and goes down

| Option | How it works | Memory at idle | First request after idle | Risk | Chosen |
|---|---|---|---|---|---|
| A. Today: always warm | Beat task pings every 10m | ~4–5 GB, always | Fast | Wastes memory 24/7 | No |
| B. Unload after every request (`keep_alive=0`) | Ollama drops the model right away | 0 | Slow, every time | Bad chat UX (each turn pays 15–60 s) | No |
| C. Separate compose service that the backend starts and stops | Backend calls the Docker API | 0 | Container start + model load | The backend needs the Docker socket, which is root on the host. A security regression. | No |
| **D. Idle timeout + warm on intent** | Ollama's own `keep_alive` unloads after N idle minutes. The UI calls `POST /api/llm/warm` when the user opens chat or focuses mood search, so loading starts while they type. | 0 after N minutes | Mostly hidden behind typing time | Low. Uses features Ollama already has. | **Yes** |

Why D: Ollama already loads lazily and unloads on idle; our beat task is the
only thing that stops it from doing that. Removing the task and adding a
cheap "get ready" signal from the UI gives on-demand behaviour with no new
moving parts. The warm call is fire-and-forget (HTTP 202), skips work when
the model is already loaded, and never blocks a request.

### Health check meaning

`/health` means: "this API process is accepting requests." The lifespan hook
runs before uvicorn accepts connections, so a 200 also means the embedding
model warm-up has run (it either loaded from disk or logged a warning and
will lazy-load). `/health` does **not** check Ollama, and must not: the LLM
is optional for most pages and, after Phase 2, is expected to be unloaded
most of the time. LLM state is reported separately (Phase 2,
`GET /api/llm/status`).

### Security
- No new network egress. Phase 1 removes egress at runtime.
- Phase 2's warm endpoint sits behind the existing API key, like every other
  `/api/llm` route, and does nothing but load a model we already serve.
- Option C was rejected because of Docker socket exposure.

---

## 4. Implementation plan

### Phase 1 — Offline startup for the embedding model ✅ (PR #303)

**Goal**: the backend boots from model files baked into the image and never
calls the Hugging Face Hub.

**Changes**:
- `backend/services/embeddings.py` — load with `local_files_only=True`;
  raise `EmbeddingModelUnavailable` with a fix-it message when files are
  missing; add `download_model()` and a `--download` CLI; add `is_loaded()`.
- `backend/Dockerfile` — `HF_HOME=/opt/hf-cache`, download the model at build
  time, then set `HF_HUB_OFFLINE=1` and `TRANSFORMERS_OFFLINE=1`.
- `docs/architecture.md` — note that the model is baked into the image.

**Test plan**:
- Unit: `get_embedder()` passes `local_files_only=True`.
- Unit: a missing-files `OSError` becomes `EmbeddingModelUnavailable` and the
  message names the rebuild command; other errors pass through unchanged.
- Unit: `download_model()` loads with downloads allowed (`local_files_only=False`).
- Unit: `is_loaded()` reflects the cached singleton.
- Manual: `docker compose build backend && docker compose up -d backend`
  with networking to huggingface.co blocked; the backend reaches healthy and
  logs no Hub requests.

### Phase 2 — LLM on demand ✅

**Goal**: the LLM unloads when idle and starts loading when the user is about
to use it.

**Changes**:
- `backend/tasks/celery_app.py` — remove `warm-ollama-frequently`.
- `backend/tasks/sync_tasks.py` — remove `warm_ollama_task`.
- `docker-compose.yml` — `OLLAMA_KEEP_ALIVE: ${OLLAMA_KEEP_ALIVE:-15m}`.
- `backend/llm/ollama_client.py` — `model_status()` (from Ollama's
  `/api/ps`: `loaded` or `unloaded`, plus when it will expire); `warm_model()`
  returns early when already loaded.
- `backend/api/llm.py` — `POST /api/llm/warm` (202, runs `warm_model` as a
  background task) and `GET /api/llm/status`.
- Frontend — `lib/assistantWarmup.ts` calls warm when the chat page mounts
  and when the mood-search box gets focus (throttled to one request per 60 s,
  shared across pages; failures are ignored). The "waking up" note stays a
  nice-to-have: `GET /api/llm/status` is ready for it, the UI does not read it yet.

**Test plan**:
- Unit: `model_status()` maps `/api/ps` output to `loaded`/`unloaded`;
  Ollama down maps to `unavailable`, never an exception.
- Unit: `warm_model()` skips the generate call when already loaded.
- Integration: `POST /api/llm/warm` returns 202 immediately and schedules the
  warm; requires the API key. `GET /api/llm/status` returns the mapped state.
- Integration: `/health` returns 200 with Ollama unreachable.
- Frontend unit: warm is called on chat mount; the throttle sends once per window and never throws.

### Phase 3 — Embedder memory (to decide)

Each uvicorn worker (4) and each Celery worker holds its own copy of the
embedder plus the PyTorch runtime, about 400 MB each. Unloading the model in
place frees little, because PyTorch keeps its runtime memory. Options to
weigh once Phases 1 and 2 are measured: fewer uvicorn workers, one small
embedding service the others call, or ONNX runtime instead of PyTorch. No
work until we have numbers.

---

## 5. Open questions

- [ ] Phase 2: is 15 minutes the right idle timeout? Shorter saves memory
      sooner; longer avoids reloads between bursts of chat.
- [ ] Phase 2: should "Continue playing" nudges or recommendation
      explanations (generated in Celery) also warm the model, or are they
      fine paying the cold load since nobody waits on them?
- [ ] Phase 3: worth doing at all? Decide after measuring memory with
      Phases 1 and 2 live.

---

## 6. Change log

| Date | Change | Author |
|---|---|---|
| 2026-12-17 | Initial draft: offline startup (Phase 1), LLM on demand (Phase 2), embedder memory (Phase 3, undecided) | Claude |
| 2026-12-17 | Phase 1 merged (PR #303). Phase 2 built; "waking up" UI note deferred to nice-to-have | Claude |
