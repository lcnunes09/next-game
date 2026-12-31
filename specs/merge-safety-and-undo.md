# Spec: Merge Safety, Split & Undo

> **Status**: `done`
> **Area**: `full-stack` (`backend/models.py`, `backend/alembic/versions/0083_merge_history.py`, `backend/services/game_merge.py`, `backend/api/library.py`, `backend/schemas.py`, `frontend/lib/api.ts`, `frontend/types/index.ts`, `frontend/components/MergeGameDialog.tsx`, `frontend/components/GameDetailModal.tsx`, `frontend/app/(app)/library/page.tsx`, `frontend/app/(app)/settings/`)
> **Last updated**: 2026-12-30

---

## 1. Problem / motivation

Manual duplicate merging (shipped in `specs/manual-game-merge.md`) lets the user fold two library entries into one even when `game_merge.conflicts()` detects distinct `platform_game_id` values on the same platform (for example, two separate PlayStation title IDs or two Steam app IDs). Today, clicking **Merge anyway** immediately deletes the losing `Game` row and its `UserGame` entry with no extra confirmation step beyond a single warning line, no way to unlink an extra `game_platform_refs` row if the wrong two entries were combined, and no snapshot or undo mechanism to recover the deleted entry without restoring a full database backup (`next-game backup`).

This spec introduces three independent safety and recovery layers — each shippable as its own PR:

1. **Stronger conflict friction** in `MergeGameDialog` so a user cannot accidentally click through a `same_platform_conflict` warning without seeing both conflicting IDs and explicitly acknowledging them.
2. **Split / unlink duplicate platform ID** so an accidentally combined entry holding multiple `game_platform_refs` rows for the same platform can release the extra ID and let the next platform sync recreate it as its own card.
3. **Merge history snapshot & one-click Undo** so every manual merge records a restorable snapshot inside the same database transaction and can be undone from either the persistent **Undo merge** control inside `GameDetailModal` (with a lightweight post-merge toast on `/library`) or a **Recent Merges** list in Settings.

---

## 2. Requirements

### Must-have

#### Phase 1 — Stronger conflict friction in `MergeGameDialog` (frontend only)
- [x] When `POST /api/library/merge` returns HTTP `409` with `detail.code === "same_platform_conflict"`, parse and display:
  - The conflicting platform name (human-readable via `platformConfig(platform)?.label ?? platform`).
  - Both sets of conflicting `platform_game_id` values clearly (side-by-side or bulleted, matching keep/merge).
  - Fall back gracefully to the existing `detail.message` text if the backend message format cannot be parsed.
- [x] Display an explicit acknowledgement checkbox (for example: *"I understand these are separate entries on \<platform\> and merging deletes one"*).
- [x] Keep the **Merge anyway** button disabled until that checkbox is checked.
- [x] Reset the acknowledgement checkbox (and clear conflict state) whenever the user swaps keep/merge, selects a different candidate game, or closes/reopens the dialog.

#### Phase 2 — Split / unlink duplicate platform ID (backend + frontend, no migration)
- [x] Expose a game's `game_platform_refs` rows for the detail view so the UI knows when a game holds more than one ref for the same platform (for example, `CUSA19500_00` and `NPWR20850_00` on `playstation`).
- [x] Add `DELETE /api/library/game/{game_id}/platform-refs/{ref_id}` (scoped to `current_user`, owning the game in their library):
  - Returns `404` if the game is not in the user's library or the `ref_id` does not belong to `game_id`.
  - Refuses to delete the last remaining `GamePlatformRef` for that platform on the game (returns `409` with a clear message explaining at least one ID must remain per platform).
  - Deletes only that single extra `GamePlatformRef` row, commits, and calls `library_changed(user.id)`.
  - Returns a response payload confirming the removed `platform` / `platform_game_id` and a message stating the next platform sync will recreate it as its own library entry.
- [x] In `GameDetailModal`, show a subtle **Split / Unlink** control only when a game has `> 1` `GamePlatformRef` row for the same platform.
  - Clicking **Unlink** on a specific extra ID opens a confirmation step explaining that unlinking removes that ID from this game so the next platform sync recreates it as a separate card, and that it **does not restore manual notes, ratings, or review text** from before a merge.
  - After confirmation succeeds, update modal/parent state and show a toast prompting the user to run a platform sync.

#### Phase 3 — Merge history snapshot & one-click Undo (migration + backend + frontend)
- [x] Add a `merge_history` table via Alembic migration **`0083_merge_history.py`** (`down_revision = "0082"` — the current HEAD in `backend/alembic/versions/`):
  - `id` (Integer PK)
  - `user_id` (Integer FK -> `users.id` ON DELETE CASCADE, indexed, non-null)
  - `winner_game_id` (Integer, non-null — plain integer, not a cascading FK, so history survives if the winner is later deleted or merged again)
  - `loser_game_id` (Integer, non-null — plain integer since the losing `Game` row is deleted during merge)
  - `winner_name` (String(200), non-null)
  - `loser_name` (String(200), non-null)
  - `merge_source` (String(20), non-null — `"manual"` or `"auto"`)
  - `snapshot_json` (`json_column()` from `backend/models.py` — `JSON` on SQLite, `JSONB` on Postgres) storing:
    - Losing `Game` columns (excluding binary `metadata_embedding` and secrets)
    - Losing `UserGame` columns
    - Losing `UserGameSource` rows (excluding any tokens/secrets; platform metadata only)
    - Moved `GamePlatformRef` rows (`id`, `platform`, `platform_game_id`)
    - Repointed child row identifiers where feasible (`playtime_snapshots`, `switch_play_days`, `recommendations`, `wishlist`, `subscription_catalog_entries`, and `_SIMPLE_TABLES` rows that belonged to `loser_game_id`)
    - Fields copied onto `winner` via `_fill_gaps` (previous value + copied value) and onto a surviving `UserGameSource` via `_fill_source_gaps` / user choice rollups (previous value + copied value)
    - Surviving `UserGame` fields overwritten during merge (`status`, `status_locked`, `status_updated_at`, `is_favorite`, `personal_rating`, `notes`, `hidden`)
  - `created_at` (DateTime UTC, non-null, indexed)
  - `undone_at` (DateTime UTC, nullable)
- [x] Record a `merge_history` row inside the **same database transaction** before `db.delete(loser)` on manual merges (`POST /api/library/merge`). If the merge rolls back, no history row is persisted.
- [x] Add `GET /api/library/merges` (scoped to `current_user`, optional `include_undone: bool = False`, optional `winner_game_id: int | None = None`, bounded `limit` default 20 / max 100) returning recent merges ordered newest-first (`id`, `winner_game_id`, `loser_game_id`, `winner_name`, `loser_name`, `merge_source`, `created_at`, `undone_at`, `can_undo`).
- [x] Add `POST /api/library/merges/{merge_id}/undo` (scoped to `current_user`):
  - Returns `404` if `merge_id` does not exist or belongs to a different user.
  - Returns `409` if `undone_at` is already set (`already_undone`).
  - Returns `409` with a clear error if undo cannot safely complete:
    - `winner_missing`: `winner_game_id` was subsequently deleted or merged into another game.
    - `unique_conflict`: restoring `steam_appid`, `igdb_id`, or a `(platform, platform_game_id)` ref would violate a unique constraint because another row now holds that value.
    - `newer_merge_exists`: optional safety guard if the same `winner_game_id` was involved in a later non-undone merge (user should undo the newer merge first).
  - In a single DB transaction:
    1. Releases any unique fields (`steam_appid`, `igdb_id`) from `winner` back to the restored loser *only if* `winner` received them from `loser` during that merge and still holds that exact value.
    2. Recreates the losing `Game` row (preserving its original `id` only if unused; otherwise letting Postgres/SQLite assign a new ID and noting it in the response).
    3. Moves back the recorded `GamePlatformRef` rows to the restored `Game` (skipping/failing cleanly on collision as above).
    4. Recreates the losing `UserGame` and its `UserGameSource` rows, and moves back repointed child rows where recorded.
    5. Rolls back `_fill_gaps` / `_fill_source_gaps` / surviving `UserGame` fields **only** where the winner still holds the exact value copied by that merge (never overwriting edits the user made after merging).
    6. Recomputes rollups via `library_rollup.recompute()` for both entries.
    7. Marks `undone_at = now(UTC)` on the `merge_history` row.
  - Calls `library_changed(user.id)` after commit.
  - Returns both restored/updated `UserGameRead` entries plus undo status.
- [x] Frontend:
  - In `GameDetailModal`, show reversible merges targeting the open game persistently alongside **Split / Unlink duplicate platform IDs** (and show the block when either exists) with an **Undo merge** button wired to `POST /api/library/merges/{merge_id}/undo`.
  - After a manual merge succeeds on the Library page, show a lightweight toast pointing the user to the game's details or Settings (no ephemeral top-of-page banner).
  - Add a **Recent Merges** list in Settings displaying recent merges (names, date, source, undone badge) with an **Undo** button for reversible entries.
- [x] Security & privacy:
  - `snapshot_json` must never contain secrets, OAuth tokens, cookies, API keys, or binary blobs (no `platform_accounts` data is snapshotted).
  - All merge history and undo endpoints strictly enforce `current_user.id == MergeHistory.user_id`.

### Nice-to-have
- [ ] Include structured `conflict: { platform, loser_ids, winner_ids }` fields alongside `detail.message` on `409 same_platform_conflict` from `POST /api/library/merge` so future UI never needs to parse message text.
- [x] Snapshot automatic merges from `backend/api/igdb.py` (`merge_source="auto"`) as well, with a retention policy (see decision table below).
- [ ] Link each row in **Recent Merges** directly to open the surviving game's `GameDetailModal`.

### Out of scope
- Bulk undo or reverting an entire historical chain automatically (undo one merge at a time, newest-first when overlapping).
- Restoring `metadata_embedding` binary vectors inside `snapshot_json` (the embedding job regenerates embeddings for restored rows automatically).
- Automatic duplicate detection or scheduled merge suggestions.
- Changing how `game_merge.conflicts()` evaluates conflicts during automatic IGDB matching.

---

## 3. Architectural considerations

Existing `backend/api/library.py` derives the active user from the JWT session via `Depends(current_user)` rather than a `{steam_id}` path parameter (for example, `POST /api/library/merge` and `GET /api/library/game/{game_id}`). All new endpoints in this spec follow that existing convention — no `{steam_id}` segment is added to the URL paths.

| Decision | Option A | Option B | Chosen | Reason |
|---|---|---|---|---|
| Phase 1 conflict parsing | Add structured fields to backend `409` now | Parse existing `409` `detail.message` in frontend | B (Phase 1) | Keeps Phase 1 strictly frontend-only and independently shippable; structured fields remain a nice-to-have follow-up |
| Phase 2 platform ref exposure | Embed `platform_refs` on every `UserGameRead` in `GET /api/library` | Load on `GET /api/library/game/{game_id}` (or dedicated `GET /api/library/game/{game_id}/platform-refs`) | B (`GET /api/library/game/{game_id}/platform-refs` when modal opens) | Avoids inflating the 500-row library list payload with refs that are only needed when viewing a single game's detail modal |
| Phase 2 last-ref deletion status | `400 Bad Request` | `409 Conflict` | B (`409 Conflict`) | Reflects a state invariant conflict ("cannot remove the last platform ID for this platform") rather than a malformed request |
| Phase 3 `merge_history.snapshot_json` type | Plain `JSON` | `json_column()` (`JSON` on SQLite, `JSONB` on Postgres) | B | Matches the repo convention in `backend/models.py` so tests run on SQLite while production uses Postgres JSONB |
| Phase 3 auto-merge snapshotting (`api/igdb.py`) | Snapshot both `manual` and `auto` in Phase 3 | Snapshot `manual` only in Phase 3; gate `auto` separately | B (manual first, `merge_source` column ready) | Manual merges are low-volume, user-initiated, and include forced conflict overrides. Auto-merges can run in batches during enrichment; adding `merge_source` now keeps the schema ready without inflating table size or risking unexpected rollbacks of catalog-hygiene merges before owner review (see Open Questions) |
| Phase 3 safe field rollback | Always overwrite winner fields with pre-merge snapshot | Only roll back fields where winner still holds the exact value copied by the merge | B | Prevents undo from silently erasing notes, ratings, or metadata edits the user made after merging |
| Phase 3 loser `Game.id` on restore | Always require original `loser_game_id` | Reuse original `id` if free, otherwise assign a new PK and return it | B | Guarantees undo works cleanly even if Postgres sequence state or an unrelated row reused the ID |
| Phase 3 overlapping merges on same winner | Allow arbitrary out-of-order undo | Refuse (`409 newer_merge_exists`) when a newer non-undone merge targeted the same `winner_game_id` | B | Keeps snapshot deltas deterministic and avoids corrupting gap-fill rollbacks across chained merges |
| Phase 3 endpoint auth | `{steam_id}` in path | `Depends(current_user)` | B | Matches every other endpoint in `backend/api/library.py` |

### Constraints, performance, and security
- **Migration numbering**: Latest Alembic revision on HEAD is `0082` (`backend/alembic/versions/0082_platform_account_sync_outcome.py`, revising `0081`). Phase 3 adds `0083_merge_history.py` with `down_revision = "0082"`. *(Note: `46a5416dd43a_add_igdb_slug_to_games.py` is a historical branch revising `0010` and is not the current head.)*
- **Partial unique indexes on `games`**: `ix_games_steam_appid` and `ix_games_igdb_id` are unique where non-null. Restoring a loser that handed over either value must clear it from the winner and `db.flush()` before inserting the loser (the reverse of `game_merge._hand_over_unique`).
- **Cascade safety**: `UserGame.sources` cascades `delete-orphan`. Just as in `game_merge._merge_library_entries`, any repointing of `UserGameSource` rows requires `db.flush()` before deleting/mutating parent rows.
- **Data scoping**: Every query against `MergeHistory` and `GamePlatformRef` filters by `user_id == user.id` (or joins `UserGame` with `UserGame.user_id == user.id`).
- **No secrets**: `snapshot_json` only serializes game metadata, ownership/source stats, and ref IDs — never `PlatformAccount` rows, tokens, or `AUTH_SECRET`.

---

## 4. Implementation plan

Each phase maps to **one focused PR**. Phases 1 and 2 are independent of each other; Phase 3 introduces migration `0083`.

### Phase 1 — Stronger conflict friction in `MergeGameDialog`

**Goal**: Show the conflicting platform name and both sets of platform IDs on `409 same_platform_conflict`, and require an explicit acknowledgement checkbox before enabling **Merge anyway**.

**Changes**:
- `frontend/components/MergeGameDialog.tsx`:
  - Add a pure helper (e.g., `parseConflictDetails(raw: string)`) that parses `detail.message` (`owned separately on <platform>: [...] and [...]`) into `{ platformLabel, loserIds, winnerIds, fallbackMessage }`.
  - Add `conflictAcknowledged` boolean state (`useState(false)`).
  - Render the parsed platform label and both ID lists inside the `role="alert"` warning block (falling back to `fallbackMessage` if parsing fails).
  - Render an accessible checkbox (`<input type="checkbox">` with associated `<label>`): *"I understand these are separate entries on {platformLabel} and merging deletes one."*
  - Disable **Merge anyway** when `!conflictAcknowledged || submitting || !winner || !loser`.
  - Reset `conflictAcknowledged` to `false` whenever:
    - the user clicks **Swap keep / merge**,
    - the user selects a different candidate game,
    - a new `409` conflict arrives,
    - the dialog closes/resets.

**Test plan**:
- Unit (`frontend/tests/unit/components/MergeGameDialog.test.tsx`):
  - Parses a `409 same_platform_conflict` message into platform label and both ID lists and displays them clearly.
  - Falls back cleanly when a `409` response contains an unparseable message string.
  - **Merge anyway** is disabled initially after `409` and becomes enabled only when the acknowledgement checkbox is checked.
  - Checking the box and clicking **Merge anyway** calls `mergeLibraryGames` with `allow_same_platform_conflict: true`.
  - Swapping keep/merge resets both the conflict warning and the acknowledgement checkbox.
  - Selecting a different candidate game resets both the conflict warning and the acknowledgement checkbox.
  - Closing and reopening the dialog resets the checkbox.

### Phase 2 — Split / unlink duplicate platform ID

**Goal**: Let users unlink an extra `GamePlatformRef` row when a game holds multiple IDs for the same platform, without deleting the last ref for that platform or requiring a migration.

**Changes**:
- `backend/schemas.py`:
  - Add `GamePlatformRefRead` (`id`, `platform`, `platform_game_id`).
  - Add `UnlinkPlatformRefResponse` (`removed_ref_id`, `platform`, `platform_game_id`, `message`, `remaining_refs: list[GamePlatformRefRead]`).
- `backend/api/library.py`:
  - Add `GET /api/library/game/{game_id}/platform-refs` returning `list[GamePlatformRefRead]` for a game owned by `current_user` (`404` if not in library).
  - Add `DELETE /api/library/game/{game_id}/platform-refs/{ref_id}`:
    - Verifies `current_user` owns `game_id` (`404` if not).
    - Verifies `ref_id` exists on `game_id` (`404` if not).
    - Counts `GamePlatformRef` rows for `(game_id, ref.platform)`. If `<= 1`, raises `409 Conflict` (`"Cannot remove the last platform ID for this platform."`).
    - Deletes only that single `GamePlatformRef` row, commits, and calls `library_changed(user.id)`.
    - Returns `UnlinkPlatformRefResponse` with a message noting the next platform sync will recreate the entry as its own card.
- `frontend/types/index.ts`:
  - Add `GamePlatformRef` and `UnlinkPlatformRefResponse` types.
- `frontend/lib/api.ts`:
  - Export `getGamePlatformRefs(gameId: number)` and `unlinkPlatformRef(gameId: number, refId: number)`.
- `frontend/components/GameDetailModal.tsx`:
  - For owned library games (`inLibrary`), fetch `getGamePlatformRefs(game.id)` when the modal opens.
  - Compute which platforms have `> 1` ref. Only when at least one platform has multiple refs, render a subtle **Split / Unlink** section listing the duplicate IDs for that platform.
  - Clicking **Unlink** opens `ConfirmDialog` explaining that:
    - this removes the selected platform ID from this game so the next platform sync recreates it as its own card,
    - it **does not restore manual notes, ratings, or review text** from before a merge.
  - On confirm, call `unlinkPlatformRef(game.id, ref.id)`, update local refs state, and show a toast prompting the user to run a platform sync.

**Test plan**:
- Backend integration (`backend/tests/integration/api/test_library_platform_refs.py`):
  - `GET` returns refs ordered deterministically for an owned game; `404` for a game not in the user's library.
  - `DELETE` succeeds when a game holds 2 refs for the same platform, removes only the requested ref, leaves the sibling intact, returns remaining refs + sync message, and invalidates library cache.
  - `DELETE` returns `409` when attempting to delete the last remaining ref for that platform.
  - `DELETE` returns `404` when `ref_id` belongs to a different game or does not exist.
  - `DELETE` returns `404` when the game is not owned by the current user.
- Frontend unit (`frontend/tests/unit/components/GameDetailModal.test.tsx`):
  - **Split / Unlink** control is hidden when every platform has `<= 1` ref.
  - **Split / Unlink** control appears when a platform has `> 1` ref.
  - Clicking **Unlink** opens the confirmation copy mentioning sync and that manual notes/ratings are not restored.
  - Confirming calls `unlinkPlatformRef`, updates the displayed refs list (hiding the section once back to 1 ref), and triggers the sync toast.

### Phase 3 — Merge history snapshot & one-click Undo

**Goal**: Record a restorable snapshot of every manual merge in the same DB transaction and provide one-click undo via API, `GameDetailModal` (with a lightweight post-merge toast on `/library`), and Settings **Recent Merges** list.

**Changes**:
- `backend/models.py`:
  - Add `MergeHistory` model (`merge_history` table) using `json_column()` for `snapshot_json`.
  - Add `merge_history_retention_days` column on `User` (`users.merge_history_retention_days`, integer non-null, default `90`, `0` = never prune).
- `backend/alembic/versions/0083_merge_history.py`:
  - Add `users.merge_history_retention_days` (`server_default="90"`) and create `merge_history` table with indexes on `user_id` and `created_at` (`down_revision = "0082"`), with matching `downgrade()`.
- `backend/services/game_merge.py`:
  - Add `build_merge_snapshot(db, loser, winner) -> dict` capturing losing `Game`, `UserGame`, `UserGameSource` rows, moved `GamePlatformRef` rows, repointed child rows, and exact pre-/post-values for fields updated on `winner` / surviving `UserGame` / surviving `UserGameSource`.
  - Add `record_merge_history(db, user_id, loser, winner, snapshot, merge_source="manual") -> MergeHistory` called inside the same transaction before `db.delete(loser)` in `merge_library_games`.
  - Add `undo_merge(db, user_id, merge_id) -> UndoMergeResult` implementing:
    - ownership & `undone_at` check (`404` / `409 already_undone`),
    - `winner_missing` check (`409`),
    - `newer_merge_exists` check (`409`),
    - unique constraint pre-flight check (`steam_appid`, `igdb_id`, `game_platform_refs`) (`409 unique_conflict`),
    - safe reversal of `_hand_over_unique`, recreation of losing `Game` / `UserGame` / `UserGameSource`, restoration of `GamePlatformRef`s and recorded child rows, safe rollback of `_fill_gaps` / `_fill_source_gaps` / surviving `UserGame` fields only where still matching the copied value,
    - `library_rollup.recompute()` for both entries,
    - stamping `undone_at`.
  - Update `merge()` signature backwards-compatibly (e.g. optional `record_for_user_id: int | None = None, merge_source: str = "manual"`) or expose a thin `merge_with_history()` helper so existing callers stay unchanged until explicitly opted in.
- `backend/schemas.py`:
  - Add `MergeHistoryRead` and `UndoMergeResponse` (`merge_id`, `restored: UserGameRead`, `winner: UserGameRead`, `undone_at`).
  - Update `POST /api/library/merge` to return `LibraryMergeResponse(UserGameRead)` with an added `merge_id: int` field (backwards-compatible with all existing `UserGameRead` fields, typed in OpenAPI/TypeScript, and avoids custom CORS `expose_headers`).
  - Add a configurable **Merge history retention (days)** setting on the user profile (default `90`, `0` = never prune) exposed in Settings, and prune expired `merge_history` rows (where `created_at < now - retention_days`).
- `backend/api/library.py`:
  - Wire `record_merge_history` into `POST /api/library/merge` within the same `db.commit()` transaction.
  - Add `GET /api/library/merges` (`include_undone: bool = False`, `winner_game_id: int | None = None`, `limit: int = Query(20, ge=1, le=100)`).
  - Add `POST /api/library/merges/{merge_id}/undo`.
- `frontend/types/index.ts` & `frontend/lib/api.ts`:
  - Add `MergeHistoryEntry`, `UndoMergeResponse`, `getRecentMerges(opts)`, `undoLibraryMerge(mergeId)`.
- `frontend/components/GameDetailModal.tsx`:
  - Show reversible merges targeting the open game persistently alongside **Split / Unlink duplicate platform IDs** with an **Undo merge** button wired to `undoLibraryMerge`.
- `frontend/app/(app)/library/page.tsx`:
  - After `onMerge`, display a lightweight toast pointing the user to the game's details or Settings (no ephemeral top-of-page banner), and refresh library/stats when undo succeeds.
- `frontend/app/(app)/settings/` (Settings tab):
  - Add a **Recent Merges** section listing recent merges (winner/loser names, timestamp, manual/auto badge, undone status) with an **Undo** button for reversible rows and clear error toasts for `409` cases.

**Test plan**:
- Migration test: verify `0083` upgrades cleanly from `0082` and downgrades cleanly back to `0082`.
- Backend unit (`backend/tests/unit/services/test_game_merge_undo.py`):
  - Snapshot captures losing `Game`, `UserGame`, `UserGameSource`, moved `GamePlatformRef`s, and copied gap-fill values; contains no binary embeddings or secrets.
  - Undo restores loser, moves back platform refs, rolls back gap-fills that still match copied value, preserves edits made to winner after the merge, and recomputes rollups for both entries.
  - Undo reverses `_hand_over_unique` for `steam_appid` / `igdb_id` without triggering `UniqueViolation`.
- Backend integration (`backend/tests/integration/api/test_library_merge_history.py`):
  - Manual merge creates a `merge_history` row in the same transaction; failed merge (`409`) creates no row.
  - `GET /api/library/merges` returns only the current user's merges, newest-first, respecting `include_undone`.
  - `POST /api/library/merges/{id}/undo` restores both entries, marks `undone_at`, and invalidates cache.
  - Edge cases: `409` when already undone; `409` when winner was deleted/merged later; `409` on `newer_merge_exists`; `409` when unique key (`steam_appid`/`igdb_id`/platform ref) is now held by a third game; `404` for another user's `merge_id`.
- Frontend unit:
  - Post-merge banner/toast in Library triggers `undoLibraryMerge` and refreshes library state.
  - Settings **Recent Merges** list renders merges, hides/disables Undo on already-undone entries, and calls `undoLibraryMerge` on click with proper error toast on `409`.

---

## 5. Open questions

All open questions resolved on 2026-12-30:

- [x] **Phase 3 — Auto-merge snapshotting**: Manual-only in Phase 3 (`merge_source` column kept ready for future opt-in).
- [x] **Phase 3 — `POST /api/library/merge` response shape**: Return `LibraryMergeResponse(UserGameRead)` with `merge_id: int` (standard REST best practice — backwards-compatible JSON body, typed in OpenAPI/TS, no custom CORS header needed).
- [x] **Phase 3 — Retention policy for `merge_history`**: Prune expired snapshots using a configurable retention-days setting exposed in Settings (default `90` days).
- [x] **Owner sign-off**: Spec approved; Phase 1 cleared for implementation.

---

## 6. Change log

| Date | Change | Author |
|---|---|---|
| 2026-12-30 | Initial spec drafted covering Phase 1 (conflict friction), Phase 2 (split/unlink platform ref), and Phase 3 (merge history snapshot & undo) | spec-writer |
| 2026-12-30 | Spec approved; recorded Phase 3 decisions (manual-only snapshotting, `LibraryMergeResponse` with `merge_id`, configurable retention pruning in Settings) | owner |
| 2026-12-30 | Phase 3 implemented: `users.merge_history_retention_days` + `merge_history` table (`0083_merge_history.py`), manual merge snapshotting/pruning/undo endpoints, Library post-merge Undo banner, and Settings Recent Merges card | builder |
| 2026-12-30 | Phase 3 refinement: move **Undo merge** out of the ephemeral top-of-page banner on `/library` into `GameDetailModal` persistently alongside **Split / Unlink duplicate platform IDs**; add optional `winner_game_id` filter to `GET /api/library/merges`; replace `/library` post-merge banner with a lightweight toast | builder |
| 2026-12-30 | Closed out spec as `done` across merged PRs #484 (`feat/merge-conflict-friction`), #485 (`fix/merge-dialog-conflict-polish`), #486 (`feat/split-platform-refs`), #487 (`feat/merge-history-undo`), #488 (`feat/modal-undo-merge`), and #489 (`fix/modal-undo-polish`) | release-keeper |
| 2026-12-31 | Opted automatic IGDB merges in `backend/api/igdb.py` into `merge_history` with `merge_source="auto"` for owning users, reusing `users.merge_history_retention_days` pruning (catalog-only merges and blocked conflicts record no row) | builder |
