# Spec: IGDB Platform Availability

> **Status**: `done` — Phases 1–2 shipped (availability stored and shown, exclusives flagged); filtering and sorting by availability remain a nice-to-have
> **Area**: `full-stack`
> **Last updated**: 2026-12-20

---

## 1. Problem / motivation

The app tracks which platform *the user* owns a game on (Steam/Xbox/PSN,
via linked-account sync), but never surfaces which platforms a game is
*actually available on at all*. On Catalog/Discover this makes it
impossible to tell where to get an unowned game; on Wishlist specifically
the user has no way to know which platform to buy it for; and there is no
way to see that a game is a platform exclusive. IGDB already returns this
(`platforms.name`) on the same enrichment/ingest calls this app already
makes — it was requested in one unused query and silently dropped
everywhere else, and never persisted.

---

## 2. Requirements

### Must-have
- [x] `Game.igdb_platforms` persists IGDB's own platform-name list,
      distinct from `UserGame.platforms` (ownership).
- [x] Captured at zero extra IGDB request cost (same call, one more field).
- [x] A one-time backfill path for the ~10k already-enriched catalog rows
      (the column is null for everything until re-checked).
- [ ] Shown on Catalog, Discover, Library, and Wishlist cards, and in the
      game detail modal.
- [ ] A game available on exactly one platform family is flagged as an
      exclusive.

### Nice-to-have
- [ ] Filtering/sorting by platform availability.

### Out of scope
- Per-platform pricing or storefront links.
- Reconciling IGDB's platform list against this app's own ownership
  system beyond visual "available on" info — no automated purchase flow.
- Nintendo Switch (this app has no Switch account/ownership concept at
  all, matching the existing `NEW_RELEASE_PLATFORM_IDS` exclusion
  reasoning) — Switch availability may still be *displayed* if IGDB
  reports it, but nothing in this app assumes Switch is actionable.

---

## 3. Architectural considerations

| Decision | Option A | Option B | Chosen | Reason |
|---|---|---|---|---|
| Storage shape | `ARRAY(String)` of IGDB platform names | `ARRAY(Integer)` of IGDB platform ids | A | Matches `genres`/`themes` precedent exactly; no separate id→name lookup needed at read time, unlike `igdb_dlc_ids` (ids only, ownership question, not display). |
| Where it's captured | New dedicated IGDB call | Extra field on existing enrichment/ingest calls | B | Every call site already requests a wide field list through the same rate-limited `igdb_query` chokepoint — one more `platforms.name` field is free. |
| Existing rows | Wait for natural re-enrichment (90-day staleness cycle) | One-time targeted backfill | B | Matches `backfill_cover_url`/`backfill_artwork_url`/`backfill_version_parent` precedent — the feature is not useful to the user if most of the catalog silently shows nothing for months. |
| Frontend platform-name mapping | Extend `PLATFORM_CONFIG` (ownership) | New, separate normalizer | B | IGDB's platform-name vocabulary ("PC (Microsoft Windows)", "PlayStation 5") is different from this app's own closed ownership enum (`"steam"`/`"xbox"`/`"playstation"`) and answers a different question (catalog availability vs. this user's ownership) — conflating them would make one badge answer two questions. |

---

## 4. Implementation plan

### Phase 1 — Backend: capture and persist IGDB platform data

**Goal**: `Game.igdb_platforms` exists, is populated by every enrichment/
ingest path going forward, and a one-time live backfill catches up the
existing catalog.

**Changes**:
- `backend/alembic/versions/0065_game_igdb_platforms.py` — new nullable
  `games.igdb_platforms` `ARRAY(String)` column.
- `backend/models.py` — `Game.igdb_platforms` column.
- `backend/api/igdb.py` — `platforms.name` added to `_GAME_DETAIL_FIELDS`;
  `parse_igdb_data()` flattens it into `igdb_platforms`.
- `backend/services/igdb_catalog.py` — `platforms.name` added to the
  catalog/new-releases/upcoming-releases field lists; `_parse_catalog_game()`
  flattens it; `_upsert_catalog_game()` persists it on insert (the generic
  update loop already picks it up); new `backfill_platforms(db, game_ids=None)`
  one-time re-fetch, same shape as `backfill_cover_url`.
- `backend/schemas.py` — `GameRead.igdb_platforms`.

**Test plan**:
- Unit: `_parse_catalog_game`/`parse_igdb_data` flatten `platforms.name`
  correctly, empty when absent; `_upsert_catalog_game` insert/update
  persist it; `backfill_platforms` (populates, ignores unenriched/
  unmatched/already-populated, empty-list-not-null when IGDB has none,
  batches past `BATCH_SIZE`); field-list assertions confirm
  `platforms.name` is requested on the catalog/new-releases/upcoming-
  releases queries.
- Integration: `parse_igdb_data` full-payload and missing-field cases.

### Phase 2 — Frontend: show availability, flag exclusives

**Goal**: "Available on" renders on Catalog, Discover, Library, and
Wishlist cards and the detail modal; a single-platform-family game is
visibly flagged as an exclusive.

**Changes**:
- `frontend/types/index.ts` — `Game.igdb_platforms`.
- `frontend/lib/igdbPlatforms.ts` (new) — normalizes IGDB's raw platform
  name strings into a small canonical set (PC/PlayStation/Xbox/Switch/
  other) with icon + label, and an `isExclusive(igdb_platforms)` helper.
- `frontend/components/GameCard.tsx`, `DiscoverCard.tsx`,
  `GameDetailModal.tsx` — render an "Available on" row/section; an
  exclusive gets a distinct badge treatment, not just a one-item list.

**Test plan**:
- Unit: `igdbPlatforms.ts` normalization (name-variant mapping, unknown
  names degrade gracefully) and `isExclusive` (single family vs. multiple,
  empty/null list is never "exclusive").
- Component: each card renders the row when data is present, omits it
  when `igdb_platforms` is null/empty (never a fabricated "no platforms"
  claim), and shows the exclusive treatment correctly.

---

## 5. Open questions

- [x] Where should this show, and why does it matter to the user? —
      resolved: Catalog/Discover/Library/Wishlist/detail modal; Wishlist
      (where to buy) and exclusivity are the primary motivations.

---

## 6. Change log

| Date | Change | Author |
|---|---|---|
| 2026-09-06 | Initial draft; Phase 1 implemented | Claude |
