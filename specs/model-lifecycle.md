# Spec: Model lifecycle (offline startup, on-demand LLM)

> **Status**: `done` — all four phases shipped: Phase 1 (#303), Phase 2 (#304), Phase 4 and the "waking up" note (#335, #342), Phase 3 (#343). Tuning questions in section 5 stay open, and a real Docker run of the embedder service is not recorded
> **Area**: `backend` | `ml` | `infra`
> **Last updated**: 2026-12-23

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

- [x] The AI is optional: with it turned off, no Ollama container runs, no
      model is downloaded or kept in memory, and the AI features say so
      instead of failing (Phase 4).

### Nice-to-have
- [x] The UI shows "Waking up the assistant…" while the LLM loads, with clear messages when the load is slow or the assistant cannot be reached (Phase 2).
- [x] One copy of the embedding model for the whole app, and none while it is unused (Phase 3).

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
- Frontend, "waking up" note (done): `useAssistantReadiness` reads
  `GET /api/llm/status` every 3 s while the model is `unloaded`. States:
  `waking` (note: "Waking up the assistant, the first answer can take a
  minute."), `ready` (hidden), `slow` (still unloaded after 2 minutes; polling
  stops, note says it is taking longer than usual), `unavailable` (note says
  the assistant cannot be reached and points to `next-game status`). A failed
  status call counts as ready. `AssistantWakeNote` shows it on Chat and above
  the Mood Search box, only when the AI is on. It is a `role="status"` live
  region with an icon and words in every state (not color-only), and its
  spinner stops for reduced motion.

**Test plan**:
- Unit: `model_status()` maps `/api/ps` output to `loaded`/`unloaded`;
  Ollama down maps to `unavailable`, never an exception.
- Unit: `warm_model()` skips the generate call when already loaded.
- Integration: `POST /api/llm/warm` returns 202 immediately and schedules the
  warm; requires the API key. `GET /api/llm/status` returns the mapped state.
- Integration: `/health` returns 200 with Ollama unreachable.
- Frontend unit: warm is called on chat mount; the throttle sends once per window and never throws.

### Phase 4 — AI optional ✅ (PR #335)

**Goal**: people whose computers cannot run a 7B model can use everything
else.

**Decisions**:

| Decision | Chosen | Reason |
|---|---|---|
| Default | **On** | An existing install keeps working with no action, and chat and mood search are part of what the app is for. Turning it off is one command. |
| Where the setting lives | A file in `~/.config/next-game/ai`, read by the `next-game` command | Same pattern as the LAN setting; survives restarts and updates; needs no database change and no secrets. |
| How the backend learns it | `AI_ENABLED` env var, filled from `NG_AI_ENABLED` in `docker-compose.yml` (default `true`) | One switch, set by the command only. A plain `docker compose up` keeps the AI on, so nobody is surprised. |
| How Ollama stays stopped | The command never names the `ollama` service while AI is off, and `ai off` stops it | No compose profiles: they would change what a plain `docker compose up` starts. |
| Where the backend refuses | One guard in `llm/ollama_client._get_client()` raises `AiDisabled`; the chat, mood, warm, status, review-improve and model-status routes answer before touching Ollama | A single choke point means no future caller can reach Ollama by accident. Callers that already fall back when Ollama is down fall back the same way. |
| What the user sees | 503 `AI is turned off.`; `/api/llm/status` reports `disabled`; the UI reads it once (`useAiEnabled`) and shows a short notice on Chat and Mood Search and hides the writing check | Honest and short, with the command that turns it back on. |

`/health` does not read the setting. Embeddings, recommendations and syncing
do not use Ollama, so they are unchanged. Turning the AI off and on removes no
container volume: the database and `ollama_data` (the downloaded model) stay.

**Changes**: `backend/config.py` (`ai_enabled`), `llm/ollama_client.py`
(`AiDisabled`, guard, `model_status`/`warm_model`), `api/llm_router.py`,
`api/reviews.py`, `api/dataset.py`, `schemas.py`, `docker-compose.yml`,
`scripts/next-game` (`ai on|off|status`, `up`/`llm up`/`status` aware of it),
frontend (`useAiEnabled`, `AiOffNotice`, Chat, Recommendations, ReviewForm),
`docs/commands.md`, `docs/troubleshooting.md`, `README.md`.

**Test plan**:
- Backend unit: with the switch off, `_get_client()` raises `AiDisabled`,
  `model_status()` is `disabled`, `warm_model()` is `False`, `chat()` falls
  back, and none of them builds an Ollama client.
- Backend integration: chat, mood and review-improve return 503 `AI is turned
  off.` without calling the model; warm returns 202 `disabled`; status and
  model-status report `disabled`; `/health` is 200; turning it back on restores chat.
- CLI (bats): `ai off` saves, stops only Ollama and recreates only the four
  services that read the setting; nothing is removed; `up` and `llm up` never
  start Ollama while off; `ai on` reverses it; a value in the shell cannot
  change the setting; help lists the command.
- Frontend: `useAiEnabled` is `false` only for `disabled` and counts a failed
  call as on; Chat shows the notice and never warms; the review writing check is hidden.

### Phase 3 — Embedder service ✅ (PR #343)

**Goal**: the embedding model costs no memory while nobody searches, and one
copy of it, not one per process, while someone does.

**Measurements** (Linux, proportional memory so shared library pages are
counted once; PyPI PyTorch build and a random-weight model of the same shape as
`all-MiniLM-L6-v2`, because the Hugging Face Hub was not reachable from the
measuring machine; absolute numbers differ in the CPU-only image, the ratios
hold):

| What | Memory |
|---|---|
| One API or Celery process with the embedder loaded in-process | ~650 to 850 MB (private part ~480 MB) |
| The model's weights alone | ~90 MB |
| Freed by deleting the model object inside a live process | ~50 MB |
| 4 API workers + 3 Celery processes, in-process | ~5.9 GB on that build |
| Same stack through the service, model in use | ~1.1 GB |
| Same stack through the service, after the idle timeout | ~0.3 GB |

PyTorch's runtime, not the weights, is almost all of the cost, and a running
process does not give it back. Only a process that exits does. The
`backend/tools/measure_embedder_memory.py` script reproduces the table.

**Options considered**

| Option | Memory at rest | First search after idle | Cost | Chosen |
|---|---|---|---|---|
| A. Unload the model inside each worker when idle | Saves ~50 MB per process | Slow, per worker | Almost no saving | No |
| B. Fewer uvicorn workers (4 to 2) | Saves about 1 GB, model stays loaded | Fast | Halves parallel requests for no change in how the model is shared | No |
| C. One always-on embedder service | Saves about 1.4 GB, one copy stays loaded | Fast | One new service | No |
| **D. On-demand embedder service** | Web process only (~50 MB) while idle; one copy while in use | One model load (a few seconds) | One new service and a small stdin/stdout protocol | **Yes** |

Why D: it is the only option that returns the memory at rest, and it behaves
like the chat model already does (loads when used, leaves when idle). No new
dependency and no Docker socket: the service starts and stops a child process
with the standard library.

**Design**

- `embedder` service (same image, `uvicorn services.embedder_service:app`, one
  worker). It never imports PyTorch itself.
- On the first `POST /embed` it starts `services.embedder_worker` as a child
  process. The worker loads the model offline (Phase 1), announces `ready`,
  and answers one JSON line per request. A reaper stops the child after
  `NG_EMBEDDER_IDLE_SECONDS` (600) without use. Process exit is what frees the
  memory.
- `services/embeddings.py` keeps `embed_text` and `embed_batch`. With
  `EMBEDDER_URL` set they call the service (batches over 256 texts are split
  and rejoined in order); with it unset, the model loads in the process as
  before, so scripts and tests outside Docker are unchanged. The wire format is
  the raw float32 matrix, so vectors are bit-for-bit what the worker computed.
- Failures (service down, model files missing, wrong key, timeout) raise
  `EmbeddingModelUnavailable`, a `RuntimeError`, so existing fallbacks apply.
  A worker that dies between requests is replaced once, transparently.
- `/health` of the backend does not call the service and the backend no longer
  warms the model at startup. The service's own `/health` never starts the
  model; it reports `idle` or `loaded`.
- Security: `/embed` requires the app's `API_SECRET_KEY` (compared in constant
  time), the service has no published port, receives only that one secret, and
  caps the batch (512 texts) and text length (20,000 characters).
- Compose: backend, celery and celery-sync depend on the embedder with
  `service_started` (never `service_healthy`), so nothing waits for the model.

**Changes**: `backend/services/embedder_service.py`, `embedder_worker.py`,
`embeddings.py` (client mode), `main.py` (no warmup with a service),
`docker-compose.yml` (`embedder`, `EMBEDDER_URL`), `scripts/next-game`
(`embedder` in the service list), `.env.example`, `docs/architecture.md`,
`docs/troubleshooting.md`, `docs/testing.md`, `docs/commands.md`,
`docs/project-structure.md`, `backend/tools/measure_embedder_memory.py`.

**Test plan** (written first)
- Worker protocol: announces ready, answers in order, vectors survive the wire
  exactly, a bad request is an error and not a crash, exits when input closes.
- Process manager, against a real child process: nothing runs before the first
  request; one child serves many requests; an idle child is stopped and its
  process is gone; a request after idle starts a fresh child and returns the
  same vectors; use keeps it alive; a crashed child is replaced; a load failure
  or silent exit gives a clear error; a child that never becomes ready is
  killed.
- HTTP: `/health` never starts the model; `/embed` needs the key; oversize and
  non-text input are rejected; load failure is a 503 with the reason; startup
  fails loudly without the key.
- Client: results equal local embedding for the same model (single and batch);
  chunks are rejoined in order; empty batch makes no request; every failure
  maps to `EmbeddingModelUnavailable`; a process in client mode never imports
  PyTorch (checked in a fresh interpreter), and neither does the service.
- Backend startup does not load or call the embedder when a service is set.
- Compose (bats): not published, one web process, the service does not point at
  itself, clients use one URL, dependencies are `service_started`.
- Not covered here: a real Docker run of the new service and a real model load
  (the build environment has no Docker daemon and no Hugging Face access). Run
  `next-game rebuild`, search twice with a pause longer than the idle timeout
  between them, and `python tools/measure_embedder_memory.py` in the backend
  container.

---

## 5. Open questions

- [ ] Phase 2: is 15 minutes the right idle timeout? Shorter saves memory
      sooner; longer avoids reloads between bursts of chat.
- [ ] Phase 2: should "Continue playing" nudges or recommendation
      explanations (generated in Celery) also warm the model, or are they
      fine paying the cold load since nobody waits on them?
- [x] Phase 3: worth doing at all? Yes: measured ~480 MB private per process, ~5.9 GB across 7 processes on the measuring machine's build. Settled as option D.
- [ ] Phase 3: is 10 minutes the right idle timeout for the embedder? It is cheap to reload (seconds), so shorter is fine; `NG_EMBEDDER_IDLE_SECONDS` changes it.

---

## 6. Change log

| Date | Change | Author |
|---|---|---|
| 2026-12-17 | Initial draft: offline startup (Phase 1), LLM on demand (Phase 2), embedder memory (Phase 3, undecided) | Claude |
| 2026-12-17 | Phase 1 merged (PR #303). Phase 2 built; "waking up" UI note deferred to nice-to-have | Claude |
| 2026-12-21 | Phase 4 added: the AI is optional (`next-game ai on\|off\|status`), default on | Claude |
| 2026-12-21 | Phase 3 built: on-demand embedder service (option D) after measuring memory | Claude |
| 2026-12-21 | "Waking up" UI note built (Chat and Mood Search) | Claude |
| 2026-12-23 | Status set to done: Phase 3 (#343) and the waking-up note (#342) are merged | Claude |
