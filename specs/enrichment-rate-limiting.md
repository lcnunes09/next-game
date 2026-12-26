# Spec: Shared rate-limited enrichment

> **Status**: `done` — Phases 1–6 shipped; open questions in section 5 remain
> **Area**: `full-stack`
> **Last updated**: 2026-12-20

---

## 1. Problem / motivation

Opening an unenriched game in the library today triggers no meaningful
enrichment for a normal Steam-synced game. The only on-demand hook,
`POST /api/catalog/enrich/{game_id}` (`backend/api/catalog.py`), is called by
`GameDetailModal.tsx` only when `steam_appid` is missing — which is
essentially never true for a library game, since it already has one from the
Steam sync. So a freshly-synced game's genres/themes (IGDB), playtime
estimates (HLTB), and community tags stay empty until the hourly batch task's
slow rotation happens to reach it, which can take a long time for a large
library. This is the reported pain point: opening a game and being stuck
waiting on the background queue instead of seeing it enrich immediately.

Naively adding "enrich this one game right now" on open risks exceeding each
external API's real rate limit once stacked on top of the background batch
jobs, which are themselves inconsistently or brokenly throttled today:

- **IGDB** — zero throttling anywhere, despite a documented 4 req/sec limit.
- **HLTB** — only throttled inside one Celery task's own loop; several other
  call sites bypass it entirely, fully unthrottled.
- **Steam reviews** — only reachable via the hourly batch task; no on-demand
  path exists.
- **Steam community tags** (`backend/services/game_features.py`) — has a
  `_throttle()`, but it's an in-process Python global. It does not coordinate
  across the real processes that call into it: the FastAPI backend, and each
  of the Celery worker's concurrent child processes
  (`--concurrency=2` in `docker-compose.yml`). It also shares a host
  (`store.steampowered.com`) with Steam reviews, which throttles
  independently — two uncoordinated limiters against one host is very likely
  why the reviews code already has 429-handling and a 30s backoff.
- **Steam storesearch** (name-resolution for console-only games, also in
  `game_features.py`) shares that same `store.steampowered.com` host.

This spec designs one shared, cross-process rate limiter so background batch
enrichment and on-demand enrichment (opening a game) draw from the same real
ceiling per external host, with on-demand requests getting priority access —
usually instant — without background throughput ever dropping below its
current sustained rate.

**Process note**: this spec is written retroactively relative to the design
work — the design was validated and approved via a Plan Mode session first,
then written up here per `AGENTS.md`'s documented spec-driven process, which
this checkout doesn't currently enforce via hooks but which this feature
follows anyway per explicit direction. Every phase below maps 1:1 to its own
PR.

---

## 2. Requirements

### Must-have
- [ ] Opening a game in the library that is missing IGDB, HLTB, or community-tag
      data triggers enrichment immediately, without waiting for the background
      batch rotation.
- [ ] On-demand (interactive) enrichment requests are never blocked behind
      background batch throughput — near-instant in the common case.
- [ ] Background batch enrichment keeps its full current sustained throughput
      even while interactive requests are also happening.
- [ ] No external API's real/assumed rate limit is exceeded by the combination
      of background + interactive traffic, across all real processes (FastAPI
      backend + Celery worker's concurrent children).
- [ ] Rate limiting coordinates across processes (Redis-backed), not just
      within one process.
- [ ] A 429 from any host causes every process to back off, not just the
      caller that received it.
- [ ] If Redis is unreachable, enrichment degrades to per-process throttling
      rather than stopping entirely (these are free, public, read-only
      endpoints — "enrichment pauses briefly" is acceptable, "nothing
      enriches until Redis is back" is not).

### Nice-to-have
- [ ] Deleting now-redundant manual `time.sleep`/`asyncio.sleep` throttling
      scattered across call sites, replaced by the shared limiter.

### Out of scope
- **Steam reviews on-demand.** `GameDetailModal.tsx` never renders review
  data — reviews feed the RAG explanation pipeline and LLM training dataset,
  not this modal. Each game needs ~25 reviews across paginated fetches — the
  most expensive of the enrichment types — so adding on-demand review
  fetching would spend budget on the bucket most prone to 429s, for a surface
  that never shows the result. Reviews stay background-lane only.
- **Metadata embeddings.** Confirmed pure-local (`sentence-transformers`), no
  external host involved, no bucket needed — only its redundant sleep is
  removed as a drive-by cleanup.
- **A real priority queue with preemption.** Can't cancel an in-flight HTTP
  request; not worth the complexity for at most a handful of processes
  contending for a few seconds at a time.

---

## 3. Architectural considerations

| Decision | Option A | Option B | Chosen | Reason |
|---|---|---|---|---|
| Bucket granularity | Per-feature (igdb, hltb, steam_tags, steam_search, steam_reviews) | Per-host (igdb, hltb, steam_store, steamspy) | **B** | `store.steampowered.com` serves both reviews and storesearch — must be one shared budget, or two independent limiters race against the same real host limit, which is the bug already visible in today's 429s. |
| Interactive priority mechanism | Two separate buckets, fixed split (e.g. 70/30) | One bucket per host, two lanes with a reserve floor | **Reserve floor** | A fixed split permanently caps background throughput below the real rate even when nobody is browsing, fighting the actual goal (enrich the library faster). A shared bucket + floor lets background keep the full sustained rate — the reserve only limits burst size — while interactive is still guaranteed a token within `reserve/rate` seconds worst case. |
| Backoff shape | Leaky bucket (shaper, even spacing, no burst) | Token bucket (accumulates burst up to capacity) | **Token bucket** | Interactive access depends on a token already sitting there when the modal opens; a leaky bucket throws that away by design. |
| Coordination primitive | New Redis Lua script | Reuse `psn_rate_limit.py`'s exact pattern verbatim | **New script, same house style** | `psn_rate_limit` fails closed (PSN account-ban risk, no fallback). This limiter's targets are free/public/read-only, so it fails *degraded* — falls back to in-process spacing rather than blocking all enrichment when Redis is down. Different failure semantics, same module conventions (module-level functions, `safe_redis_from_url`, docstring-documented reasoning). |
| Chokepoint | Throttle at every caller | Throttle at the one function all real HTTP calls funnel through | **Chokepoint** | A higher-level function's internal call count is an assumption, not a verified fact. `igdb_query()` is confirmed as the single function every IGDB HTTP call passes through (7 call sites) — one `acquire` there covers all of them. |
| Clock source | `redis.call('TIME')` | Client-supplied `time.time()` | **Client time** | All processes share one Docker host clock; avoids an extra round-trip inside the Lua script's own logic being irrelevant since Lua scripts can't call back out — this just documents the assumption plainly. |

**Rate provenance** (only IGDB's is a documented fact; the rest are
conservative numbers chosen to match today's known-working pacing, now
actually enforced across processes instead of per-process):

| Bucket | Host | rate/s | capacity | reserve | Basis |
|---|---|---|---|---|---|
| `igdb` | `api.igdb.com` | 3.5 | 4 | 1 | Documented 4 req/s; `rate < capacity` so no 1s window exceeds it |
| `hltb` | `howlongtobeat.com` | 0.5 | 2 | 1 | Matches today's `time.sleep(2)` in the hourly task |
| `steam_store` | `store.steampowered.com` | 0.6 | 2 | 1 | Commonly cited community limit is ~200 req / 5 min; 0.6/s = 180 per 5 min. Was 0.7 (210 per 5 min, over that figure) until Phase 6. Steam reviews now call `api.steampowered.com/IUserReviewsService/GetAppReviews` (the old store endpoint was retired) but still draw from this bucket, the stricter of the two, so the shared budget with storesearch is unchanged. A non-429 failure raises `SteamReviewsError` and never marks a game `reviews_exhausted_at` |
| `steamspy` | `steamspy.com` | 1.0 | 2 | 1 | Matches today's `_MIN_REQUEST_INTERVAL_SECONDS`, now cross-process |
| `steam_web` | `api.steampowered.com` | 1.0 | 5 | 2 | Added in Phase 6. Steam's Web API terms cap a key at 100,000 calls/day; 1.0/s run flat out all day is 86,400, so the bucket can never exceed the daily quota. Per-second burst limits are undocumented |

**Async vs. sync**: `igdb_query`, `fetch_hltb_times`, `fetch_reviews`,
`enrich_game`, `enrich_game_hltb` are `async def`, called from FastAPI request
handlers — a blocking wait inside them would stall the whole event loop, not
just that request. `extract_steam_tags`, `resolve_steam_appid_by_name`,
`enrich_game_features` are sync. The limiter needs both `acquire()`
(`time.sleep`-based) and `acquire_async()` (`asyncio.sleep`-based, runs the
Lua `EVAL` via `asyncio.to_thread`) — using the wrong one at an `async def`
chokepoint is the easiest way to regress this into a production stall.

**Lua script** (atomic `EVAL`): refill `tokens` by elapsed-time × `rate`
(clamped at `capacity`); consume `cost` if `tokens - cost >= floor` (`floor`
= `reserve` for the background lane, `0` for interactive), else return
seconds-to-wait. Two traps: Redis truncates Lua numbers to integers on
return, so the script must `tostring()` the wait value or every sub-second
wait rounds to 0 and busy-loops; and the client-supplied timestamp (not
`redis.call('TIME')`) must be documented as relying on a shared host clock.
TTL per key: `max(60, capacity/rate * 10)` — a missing key means a full
bucket, correct after an idle period.

**Reconciliation with already-shipped work** (PR #65, merged before this
spec was written): `GameRead.steam_tags` and the frontend `Game.steam_tags` /
`Game.igdb_enriched_at` fields already exist. Only `GameRead.igdb_enriched_at`
(backend) and `_catalog_entry`'s nested `game` dict (`backend/api/catalog.py`)
are still missing `igdb_enriched_at`/`steam_tags` and need adding in Phase 4 —
narrower than originally scoped.

---

## 4. Implementation plan

### Phase 1 — the rate limiter module + tests

**Goal**: A standalone, fully-tested cross-process token-bucket limiter with
no call sites wired up yet.

**Changes**:
- `backend/services/rate_limiter.py` — new module:
  ```python
  class Lane(str, enum.Enum):
      INTERACTIVE = "interactive"  # may drain to zero
      BACKGROUND = "background"    # may only drain to Bucket.reserve

  @dataclass(frozen=True)
  class Bucket:
      name: str
      rate: float
      capacity: float
      reserve: float

  BUCKETS = {...}  # per table above

  class RateLimitTimeout(RuntimeError): ...

  def acquire(bucket, *, lane=Lane.BACKGROUND, timeout=30.0, cost=1.0) -> None: ...
  async def acquire_async(bucket, *, lane=Lane.BACKGROUND, timeout=30.0, cost=1.0) -> None: ...
  def try_acquire(bucket, *, lane=Lane.BACKGROUND, cost=1.0) -> float: ...
  def penalize(bucket, seconds) -> None: ...
  def reset(bucket) -> None: ...
  ```
- `backend/requirements-dev.txt` — add `fakeredis[lua]>=2.26.0` (real Lua
  engine via `lupa`, not a hand-rolled fake — a hand-transcribed fake would
  test the transcription, not the script). Guard tests with
  `pytest.importorskip("lupa")`.

**Test plan** (`backend/tests/unit/services/test_rate_limiter.py`, against
`fakeredis`, mocked clock, no real sleeping):
- Empty bucket starts full; refill clamps at capacity.
- `INTERACTIVE` drains a key to 0 while `BACKGROUND` on the same key refuses
  below `reserve`.
- Background sustained rate over N acquires is `N/rate`, not slower — proves
  the reserve is a burst limit, not a throughput cut (load-bearing property
  of the whole design).
- Two client handles sharing one `fakeredis` server produce combined rate
  `rate`, not `2×rate` — the actual cross-process bug being fixed.
- `timeout=0` raises `RateLimitTimeout` immediately.
- `penalize` blocks subsequent background acquires for the given duration.
- Redis-unreachable (`safe_redis_from_url` returns `None`) falls back to
  spaced local throttling — does not raise, does not run unthrottled.
- `acquire_async` doesn't block the event loop (a concurrent sentinel task
  is scheduled and observed to run during the wait).

### Phase 2 — wire the chokepoints (behavior-preserving)

**Goal**: Every external HTTP call funnels through the limiter, with no
change yet to how background loops handle running out of budget.

**Changes**: thread `lane: Lane = Lane.BACKGROUND` as an explicit kwarg
through each call chain (matches this codebase's explicit-with-a-comment
style over a `ContextVar`):
- `backend/api/igdb.py` `igdb_query` — `await acquire_async("igdb", lane=lane)`; thread `lane` through `find_igdb_id_by_steam`, `fetch_igdb_game`, `search_igdb_candidates`, `enrich_game`.
- `backend/api/hltb.py` `fetch_hltb_times` — `await acquire_async("hltb", lane=lane)`; thread through `enrich_game_hltb`.
- `backend/services/game_features.py` — delete `_MIN_REQUEST_INTERVAL_SECONDS`/`_last_request_at`/`_throttle_lock`/`_throttle`; `extract_steam_tags` → `acquire("steamspy", lane=lane)`; `resolve_steam_appid_by_name` → `acquire("steam_store", lane=lane)`; thread `lane` through `enrich_game_features`.
- `backend/services/steam_reviews.py` — `await acquire_async("steam_store", lane=Lane.BACKGROUND)` at the top of the pagination loop; delete `_PAGE_DELAY` and its sleep.
- `backend/services/igdb_catalog.py` — delete the now-redundant `asyncio.sleep(0.3)` call sites; update the module comment referencing it.

**Test plan**:
- Replace `test_game_features.py::TestThrottle` with a test asserting
  `extract_steam_tags`/`resolve_steam_appid_by_name` acquire the correct,
  different buckets.
- Existing IGDB/HLTB/reviews tests continue passing with the limiter mocked
  or using a real `fakeredis` instance.

### Phase 3 — background call sites adopt the shared budget

**Goal**: bound how long a background loop blocks on a single acquire, so
running out of budget stops that task cleanly instead of stalling a worker
slot — with `--concurrency=2` there are only 2 worker slots, and a stalled
task blocks `sync_library_task` behind it.

**Changes**:
- `backend/tasks/sync_tasks.py` — `enrich_igdb_task`/`enrich_pending_games` and `enrich_steam_features_task` loops: wrap with `except RateLimitTimeout: break`. `enrich_reviews_task`: delete `time.sleep(0.8)`; on a 429, `penalize("steam_store", 30)` instead of `time.sleep(30)` so all processes back off together. `enrich_hltb_task`: delete `time.sleep(2)`, fix the now-stale docstring. `embed_game_metadata_task`: delete `time.sleep(0.1)` as a drive-by (pure-local, zero HTTP).
- `backend/api/library.py` `_enrich_batch` — the single biggest unthrottled burst today (up to ~150 IGDB calls after every sync); throttled via the Phase 2 chokepoint, add the `break` pattern.
- `backend/api/recommendations.py` — `/discover` GET's inline `enrich_game_features` loop: `timeout=0` (non-blocking) and `break` on timeout — a latency fix as much as a rate-limit fix. `_refresh_bg` steps: background lane, `break` on timeout.
- `backend/api/dataset.py` — delete `_INTER_GAME_DELAY` and its sleep; `penalize("steam_store", 30)` instead of `time.sleep(_RATE_LIMIT_BACKOFF)`; `_expand_bg` now covered via the chokepoint.
- `backend/api/igdb.py`, `backend/api/hltb.py` (`/enrich-all` endpoints) — explicit `Lane.BACKGROUND`.

**Test plan**:
- Unit tests asserting a batch loop stops (doesn't raise, doesn't hang) when
  the limiter is exhausted, and that a 429 triggers `penalize` rather than a
  local sleep.

### Phase 4 — the on-demand endpoint + schema

**Goal**: opening a game in the library enriches it immediately, using the
interactive lane, without exceeding any host's budget.

**Changes**:
- `backend/schemas.py` `GameRead` — add `igdb_enriched_at: Optional[datetime] = None` (`steam_tags` already present from PR #65).
- `backend/api/catalog.py` `_catalog_entry` — add `steam_tags` to the nested `game` dict (`igdb_enriched_at` is already there).
- `backend/api/catalog.py` `enrich_catalog_game` — rewrite, same endpoint (`POST /api/catalog/enrich/{game_id}`), same try/except-and-continue style as today:
  1. steam_appid backfill (existing), now `Lane.INTERACTIVE`.
  2. New: if `game.igdb_enriched_at is None` → `await enrich_game(game, db, lane=Lane.INTERACTIVE)`.
  3. HLTB (existing), now `Lane.INTERACTIVE`.
  4. New: if `game.steam_tags is None` → `enrich_game_features` via `await run_in_threadpool(...)` — sync function, would otherwise block the event loop for up to ~2s.
  5. Overall wall-clock deadline (~8s) so the request can't hang the modal; each step independently try/except'd, continuing on `RateLimitTimeout` or failure.
  6. Return the updated game (`GameRead`-shaped), not just `steam_appid`, so the frontend can patch state without a refetch.
- No new "already tried" tracking needed — `igdb_enriched_at`/`hltb_enriched_at` are already stamped unconditionally on attempt, and `steam_tags` is already stamped `[]` on a failed attempt — opening the same game twice won't re-hit anything.

**Test plan**:
- Rewrite `test_catalog_enrichment.py::test_skip_steam_enrichment_when_already_present` — its `assert_not_called()` on IGDB is invalidated by design once the endpoint gains an IGDB branch.
- New: enriches only null fields, skips already-enriched ones, one step timing out doesn't abort the others, response carries the updated game, `enrich_game_features` doesn't run on the event loop.

### Phase 5 — frontend trigger

**Goal**: the modal actually asks for enrichment for the common case (a
Steam-synced game with a `steam_appid` but missing IGDB/HLTB/tags data), and
reflects the result without a page reload.

**Changes**:
- `frontend/components/GameDetailModal.tsx` — broaden the trigger guard from
  "only if `steam_appid` missing" to "if `steam_appid` missing, OR
  `igdb_enriched_at` missing, OR `hltb_enriched_at` missing, OR
  `steam_tags == null`" (`== null`, not falsy — `[]`, "tried, found nothing,"
  must not re-trigger). Merge the whole returned game into local state, not
  just `steam_appid`, so genres/themes/tags/HLTB all appear without a reload.
- `frontend/types/index.ts` — no change needed; `steam_tags`/`igdb_enriched_at` already present on `Game` from PR #65.

**Test plan**:
- Fires when `igdb_enriched_at` is null on a game that already has a
  `steam_appid` (the exact case that's broken today).
- Does not fire once all four signals are populated.
- Does not fire when `steam_tags === []`.

### Phase 6 — Steam Web API (`api.steampowered.com`) joins the shared budget

**Problem**: the library sync — the highest-volume external traffic this app
generates, one `GetPlayerAchievements` call per owned game — never went
through the limiter. Both sync loops (`api/library.py` `_sync_library_bg`,
`tasks/sync_tasks.py` `sync_library_task`) call Steam back-to-back, paced
only by response latency (~3-10 req/s); the "150 ms pause every 10 calls"
slows a run by ~1-2%. 429s retry with a local 0.6/1.2/2.4/4.8 s backoff that
ignores `Retry-After` and doesn't slow any other process. Separately,
`GetSchemaForGame` (same host) uses its own `steam_achievements` bucket,
which violates this spec's per-host rule.

**Changes**:
- `backend/services/rate_limiter.py` — add the `steam_web` bucket (table
  above); remove `steam_achievements` (replaced by `steam_web`, same host);
  `steam_store` 0.7 → 0.6.
- `backend/api/steam.py`:
  - `_fetch_player_achievements_raw` takes `lane: Lane = Lane.BACKGROUND`
    and acquires `steam_web` before every HTTP attempt, retries included.
  - On 429: `penalize("steam_web", wait)` so every process backs off, where
    `wait` is `Retry-After` (seconds, capped at 60) when present, else the
    existing 0.6·2^attempt. The next attempt's acquire does the waiting — no
    local `asyncio.sleep`.
  - `RateLimitTimeout` → return `None` (same as an exhausted 429: callers
    keep the last known stats).
  - Optional `stats: SteamCallStats | None` param counting `requests`,
    `rate_limited` (429s) and `budget_timeouts`, for the sync summary.
  - `fetch_achievement_detail` passes `Lane.INTERACTIVE` (user opened a game).
  - `fetch_achievement_schema` acquires `steam_web` (was `steam_achievements`).
  - `fetch_owned_games` / `fetch_player_summary` acquire `steam_web`
    (background lane; 3 calls per sync).
  - Module docstring: drop the "~200 req / 5 min" claim (that figure is the
    store's, not the Web API's) and the pause description.
- Both sync loops — delete the `% 10` pause; pass one `SteamCallStats`; log
  one summary line at the end: games, achievements fetched/skipped, 429s,
  budget timeouts, elapsed seconds.

**Expected effect**: achievement fetching runs at ≤1 req/s, so a first sync
takes roughly one second per owned game (1,000 games ≈ 17 min), in the
background. Opening a game's achievement detail stays near-instant (the
2-token reserve).

**Test plan** (`tests/unit/api/test_steam.py`):
- Each Steam Web API helper acquires the `steam_web` bucket; the sync
  fetch uses the background lane, `fetch_achievement_detail` the
  interactive lane.
- A 429 penalizes `steam_web` — with `Retry-After` when present, the
  exponential fallback otherwise, capped — and does not `asyncio.sleep`.
- A retry re-acquires a token (every HTTP attempt costs one).
- `RateLimitTimeout` returns `None` without making the request.
- `SteamCallStats` counts requests, 429s and budget timeouts.
- `tests/unit/services/test_rate_limiter.py`: `steam_web` exists with the
  documented numbers; `steam_achievements` is gone.
- Sync loops (`tests/unit/test_sync_tasks.py`, library sync tests): no
  local pause between games; the summary line is logged with the counts.

---

## 5. Open questions

- [ ] Should `penalize()` durations be host-specific (steam_store's 429s
      historically warranted 30s; IGDB has never been observed to 429) or a
      single constant? Leaning toward per-call-site, matching today's
      per-endpoint backoff values, revisit if IGDB starts 429ing.
- [ ] Thundering herd on first use: clicking through many library games
      quickly can exhaust the HLTB bucket (0.5/s) faster than IGDB's (3.5/s)
      — expect some modals to show genres/tags but not playtime yet, with
      HLTB catching up on the next hourly batch run. Treated as correct
      degradation, not a bug, but flagged here in case real usage disagrees.
- [ ] Phase 6 couples sync duration to library size (~1 s per owned game).
      `sync_state.STALE_SYNC_MAX_AGE` is 90 min, so a library above ~5,000
      games could outlive its lock and let a second sync start. Not
      addressed in Phase 6; revisit (lock heartbeat, or fetching
      achievements only for games whose playtime changed) if a real library
      gets near it.

---

## 6. Change log

| Date | Change | Author |
|---|---|---|
| 2026-08-25 | Initial draft, written up from an approved Plan Mode design; status set directly to `approved` per that prior approval | Luciana Nunes / Claude |
| 2026-11-10 | Status → `evolving`. Added Phase 6: Steam Web API (`api.steampowered.com`) joins the shared budget as `steam_web` (replacing `steam_achievements`); `steam_store` 0.7 → 0.6; sync-duration open question | Luciana Nunes / Claude |
