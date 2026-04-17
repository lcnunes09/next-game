# Spec: Recommendations Outside User's Library (Discover)

> **Status**: `evolving` — core Discover shipped in 2026-03; wishlist UX promoted to a first-class scored tab in 2026-04.
> **Area**: `full-stack`
> **Last updated**: 2026-04-16

---

## 1. Problem / motivation

The current recommender only suggests games from the user's **own backlog** (games they already own on Steam). Users have no way to discover **new games they don't own** that match their taste. This spec adds a "Discover" (or external) recommendation surface: same taste signal (playtime + ratings), same content-based scoring (TF-IDF on genres/themes/modes), but candidates are games **not** in the user's library. Data for those candidates comes from an external catalog (e.g. IGDB) ingested into the app.

---

## 2. Requirements

### Must-have
- [x] Recommend games the user **does not own** (outside their Steam library), ranked by content similarity to their taste.
- [x] Reuse the same taste profile (seeds) and content model (TF-IDF) as backlog recommendations.
- [x] Ingest and store an external catalog of games (IGDB-sourced) with metadata (genres, themes, game_modes) for scoring.
- [x] Expose external recommendations via API (e.g. `GET /recommendations/{steam_id}/discover` or query param) and show them in the UI (e.g. "Discover" tab or section).
- [x] Graceful fallback when catalog is empty or content model unavailable (e.g. IGDB rating–ordered list or empty state).
- [x] Catalog refresh job (Celery or scheduled) to keep discover pool updated.
- [x] Surface platform/store **links** when metadata allows (e.g. Steam URL when `steam_appid` is set, IGDB otherwise). **Note:** There is no separate API or UI toggle to restrict Discover to “Steam-only”; the catalog can include games without a Steam ID. If product needs a hard Steam-only filter, treat as a follow-up (see `specs/recommender-engine-enhancements.md`).
- [x] UI clearly separates "From your library" (backlog) and "Discover" (outside library); user can pin or add discover items to a wishlist — only those are persisted; show a warning that discover recommendations are not saved unless the user pins/adds them.

### Out of scope
- Collaborative filtering for discovery — same as backlog: **ALS is not blended into hybrid scores**; Discover uses **`generate_discover_recommendations()`** in `recommender/hybrid.py`: same **content + learned + novelty → MMR** pipeline as library (not TF-IDF-only).
- Purchase links or store integration (display only; no "buy" flow).
- Multi-user or social features.

**Related specs**
- `specs/recommendations.md` — backlog recommendations (owned, unplayed).
- `specs/recommender-engine-enhancements.md` (`evolving`) — product-facing ranking/label/taste priorities vs shipped code (see §1b).

---

## 3. Architectural considerations

| Decision | Option A | Option B | Chosen | Reason |
|---|---|---|---|---|
| Catalog source | IGDB (top/trending) | Steam Store API | A | We already use IGDB for metadata; Steam doesn’t expose a global catalog simply |
| Where to store catalog | Same `games` table | New `catalog_games` table | A | One Game model; "external" = games in `games` with no `UserGame` for this user. Simpler and reuses content model training |
| How candidates are chosen | All non-owned games in DB | Curated subset (e.g. top 5k by rating) | B | Catalog capped at 5000 games (top by IGDB rating) for performance and a good sample. |
| API shape | New endpoint `/discover` | Same endpoint with `?scope=discover` | **A** | Implemented: `GET /{steam_id}/discover` on the recommendations router (**full path:** `/api/recommendations/{steam_id}/discover`). Related: `POST /{steam_id}/discover/refresh`, `GET /{steam_id}/discover/explanation/{game_id}`, wishlist under `/{steam_id}/discover/wishlist` (see `backend/api/recommendations.py`). |
| Content model training | Include catalog games in training | Train on library only, score external on the fly | A | Include catalog in training so TF-IDF vocabulary covers discover candidates; we already train on all `Game` rows |

**Decisions (from open questions)**
- **Storage**: Make `steam_appid` nullable and use `igdb_id` as the unique key for catalog-only games. This keeps the single `games` table and prepares for future multi-platform (e.g. Xbox) where Steam is not the source of truth.
- **Persistence**: Discover recommendations are **computed on demand**. Only when the user explicitly **pins** or **adds to wishlist** do we persist; the UI must warn that discover results are not saved unless the user does so.
- **Catalog size**: Top 5000 games by IGDB rating (or equivalent list) for a good recommendation sample.

**Constraints**
- **HTTP paths:** The FastAPI router is mounted at **`/api/recommendations`** (see `main.py`). Example: `GET /api/recommendations/{steam_id}/discover`. The frontend uses the Next.js proxy (`lib/api.ts`); paths in this spec omit the `/api` prefix when describing router-relative routes.
- **Catalog size:** Default `catalog_size = 5000` in `config.py` (env-overridable). `get_discover_candidate_game_ids()` limits candidates with `.limit(settings.catalog_size)` ordered by `igdb_rating`.
- Content model is trained on all IGDB-enriched games in `games`. Catalog games are ingested into `games` and enriched so they have genres/themes/modes. Then `retrain_models` includes them automatically.
- Games without `steam_appid` (IGDB-only) are possible; UI/API must handle missing Steam link (e.g. show IGDB link or "Not on Steam").
- Catalog ingestion must not duplicate existing library games (match by `igdb_id` or `steam_appid`).

---

## 4. Implementation plan

### Phase 1 — Catalog ingestion (backend)

**Goal**: Populate `games` with a discover catalog from IGDB (top 5000 by rating) so we have candidates that are not in the user's library.

**Changes**:
- `backend/services/igdb_catalog.py` (or extend existing IGDB client) — fetch list of game IDs from IGDB (top 5000 by rating), then fetch details (name, genres, themes, game_modes, steam_appid if available).
- `backend/models.py` — make `steam_appid` nullable so catalog-only (IGDB-only) games can exist; use `igdb_id` as the canonical external key for catalog games. Prepares for future multi-platform (e.g. Xbox).
- Migration: make `steam_appid` nullable, add unique index on `igdb_id` (where not null) to avoid duplicate catalog entries.
- `backend/tasks/sync_tasks.py` or new task — `ingest_catalog_task`: call IGDB, upsert into `games` by `igdb_id`/`steam_appid`, run IGDB enrichment for new rows. Idempotent.
- Config: catalog size = 5000, IGDB list = top by rating (or equivalent).

**Test plan**:
- Unit: IGDB catalog fetch (mocked HTTP), upsert logic (no duplicate by igdb_id/steam_appid).
- Integration: run ingestion against test DB; assert game count and sample rows have genres/themes.

### Phase 2 — Discover API and recommender (backend)

**Goal**: Generate recommendations from the catalog (games not in the user's library), using existing content model and seed logic.

**Changes**:
- `backend/recommender/hybrid.py` — e.g. `get_discover_candidate_game_ids(user, db)`: candidates = games in `games` with no `UserGame` for this user, capped to catalog (top 5k by igdb_rating). Exclude hidden/ignored if we add that later.
- `backend/recommender/hybrid.py` — `generate_discover_recommendations(user, db, n=20)`: same seeds as backlog, candidates = discover pool, call `recommend_content(..., include_only_ids=discover_candidate_ids)`. **Return live (no persistence)** for the discover list itself.
- **Pin / wishlist**: Persist only when the user explicitly pins or adds a discover item to a wishlist (new table or column, e.g. `user_wishlist` or `recommendation_scope` + user action). Backend: endpoint(s) to pin/add to wishlist and to fetch persisted discover items.
- `backend/api/recommendations.py` — e.g. `GET /recommendations/{steam_id}/discover` (or `?scope=discover`) returning same shape as backlog recs (game_id, steam_appid, name, score, etc.); ensure nullable `steam_appid` for catalog-only games.
- `backend/schemas.py` — reuse `RecommendationRead` if shape is identical; ensure nullable `steam_appid` or optional store link for catalog-only games.
- Ensure content model is trained on all games (library + catalog). `retrain_models` already uses all IGDB-enriched games; trigger retrain after catalog ingestion or on schedule.

**Test plan**:
- Unit: `get_discover_candidate_game_ids` returns only games the user doesn’t own; `generate_discover_recommendations` returns list and respects `n`.
- Integration: with test DB (user with library + catalog games), call discover endpoint; assert 200, list of games not in library, scores present.

### Phase 3 — Frontend: Discover surface

**Goal**: Show discover recommendations in the UI, clearly separate from library (backlog), and support pin/wishlist with warning.

**Changes**:
- `frontend/lib/api.ts` — e.g. `getDiscoverRecommendations(steamId)`, optional `refreshDiscoverRecommendations(steamId)`; endpoints to pin/add discover item to wishlist.
- `frontend/app/recommendations/page.tsx` (or new route) — **clearly separate** "From your library" (backlog) and "Discover" (outside library), e.g. tabs or distinct sections. Render discover list using same card component where possible; handle missing Steam link (e.g. open IGDB or "Not on Steam").
- Copy/UX: label discover as "Games you might like (not in your library)"; **warn the user** that discover recommendations are not saved unless they pin or add to wishlist.
- Per-card actions: pin / add to wishlist for discover items; only those are persisted.

**Test plan**:
- Unit: API client called with correct path; component renders list and empty state.
- E2E: open recommendations, switch to Discover, see at least one card or empty state; confirm Library vs Discover are shown separately.

### Phase 4 — Catalog refresh and docs

**Goal**: Keep catalog up to date and document env/ops.

**Changes**:
- Celery Beat or manual trigger for `ingest_catalog_task` (e.g. weekly).
- `AGENTS.md` / `.env.example` — document any new env vars (e.g. catalog size, IGDB list).
- Update `specs/recommendations.md` to reference this spec and note that "out of scope" for external recs is now in scope via this spec.

**Test plan**:
- Integration: run catalog task; verify DB and content model retrain.

---

## 5. Open questions / resolved

- [x] **Storage**: Make `steam_appid` nullable and use `igdb_id` as unique key for catalog-only games (decided: supports future multi-platform e.g. Xbox; Steam not sole source of truth).
- [x] **Persistence**: Discover recs computed on demand; only pin/wishlist is persisted; UI warns the user (decided).
- [x] **Catalog size**: Top 5000 by IGDB rating (decided).

**Out of scope for this spec (follow-up if desired)**  
- **LLM training with catalog or extra review data**: This spec covers the **recommendation pipeline** (TF-IDF + discover catalog). Training the LLM on catalog data or feeding more reviews (e.g. Steam reviews) into the LLM is **not** part of this scope. The app already uses RAG with Steam reviews for explanation generation. Enriching the LLM with more data (catalog descriptions, more reviews) can be a separate spec once discover is shipped.

---

## 6. Change log

| Date | Change |
|---|---|
| 2026-03-12 | Initial draft: discover recommendations outside library, catalog from IGDB, phases 1–4 |
| 2026-03-12 | Resolved open questions: nullable steam_appid + igdb_id (multi-platform); on-demand discover + pin/wishlist persist + warning; catalog top 5000. Promoted catalog refresh + Steam filter to must-have. Phase 3: separate Library vs Discover, E2E required. Phase 4: no longer optional. Added note: LLM training with catalog/reviews out of scope for this spec. |
| 2026-03-12 | Spec approved; implementation may start with Phase 1. |
| 2026-03-12 | Phase 1 implemented: migration 0007, config catalog_size, services/igdb_catalog, ingest_catalog_task, unit tests. |
| 2026-03-12 | Phase 2 implemented: get_discover_candidate_game_ids, generate_discover_recommendations, GET /discover, wishlist model + endpoints, unit + integration tests. |
| 2026-03-13 | Phase 3 frontend: recommendations page now has tabs "From your library" / "Discover"; Discover tab loads getDiscoverRecommendations + getWishlist, shows warning that discover is not saved unless wishlisted, renders DiscoverCard list + wishlist section; empty state for no discover results. |
| 2026-03-13 | UI parity: removed "What to show" label; Discover cards match library cards (cover, developer, match + tooltip, genres, HLTB Story/Extra/100%, IGDB score, "Why you'd like this" via GET discover/explanation/{game_id}); platform icons (Steam + IGDB links) instead of "Not on Steam"; DiscoverItemRead + GameRead include full game object. |
| 2026-03-14 | Spec marked as `done` — all phases implemented and shipped. Feature is live with catalog ingestion, discover recommendations API, wishlist functionality, and full UI integration. |
| 2026-04-07 | Spec/code alignment: resolved API table (chosen `GET …/discover`); clarified ALS not used for Discover ranking; platform must-have reframed to links + note on no Steam-only filter; documented `/api/recommendations` prefix and `catalog_size`; cross-linked backlog + draft enhancements spec. |
| 2026-04-07 | Out-of-scope: Discover uses full **hybrid + MMR** pipeline (not `recommend_content` only); enhancements spec status `evolving`. |
| 2026-04-16 | **Wishlist promoted to scored tab** (spec `evolving`). Three-way tabs in `/recommendations`: *Library*, *Discover*, *Wishlist*. `GET /{steam_id}/discover/wishlist` now returns the same `DiscoverItemRead` payload shape as Discover (full `game`, Taste-fit score, strength, diversity badge) via a new `score_wishlist_discover_games()` helper in `recommender/hybrid.py`. Wishlisted games are also excluded from the main Discover candidate set (`get_discover_candidate_game_ids`) to avoid duplication between tabs. Refresh button on the Discover/Wishlist tabs triggers the catalog Celery job and reloads both lists. `DiscoverCard` gained `hideTasteMetrics` (unused here but supports no-score cases). Frontend type alias: `WishlistItem = DiscoverItem`. |
