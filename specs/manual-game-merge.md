# Spec: Manual Duplicate Game Merge

> **Status**: `done`
> **Area**: `full-stack` (`backend/api/library.py`, `backend/schemas.py`, `frontend/lib/api.ts`, `frontend/components/GameDetailModal.tsx`, `frontend/components/MergeGameDialog.tsx`)
> **Last updated**: 2026-12-29

---

## 1. Problem / motivation

Automatic merging in `services/game_merge.py` intentionally refuses to fold two rows when they carry different `platform_game_id` values on the same platform (protecting separate purchases such as *Ori and the Blind Forest* vs. its *Definitive Edition*). However, platforms occasionally split one game into two entries with different IDs — for example, a PlayStation game whose launcher/bonus trophy list syncs separately from the main trilogy entry (*Mass Effect* + *Legendary Edition: Mass Effect*).

Today there is no way in the UI (or API) for the user to manually merge two library rows into one.

---

## 2. Requirements

### Must-have
- [x] **Backend endpoint:** `POST /api/library/merge` accepting `{ loser_game_id, winner_game_id, allow_same_platform_conflict }`.
  - Validates that both games exist in the user's library and `loser_game_id != winner_game_id`.
  - Checks `game_merge.conflicts(db, loser, winner)`. If a conflict exists and `allow_same_platform_conflict` is `false`, returns HTTP `409 Conflict` with the conflict reason so the UI can warn the user clearly before forcing the merge.
  - When allowed (no conflict or `allow_same_platform_conflict=true`), calls `game_merge.merge(db, loser, winner)`, invalidates library/stats/recommendations caches, and returns the surviving `UserGameRead` (with activity flags attached).
- [x] **Frontend UI:** **"Merge duplicate"** action inside `GameDetailModal` (library games only).
  - Opens a clean dialog (`MergeGameDialog`) where the user searches their other library entries, picks the other game, chooses which entry to **keep** (winner) and which to **merge into it** (loser), and previews playtime, achievement counts, and platform sources.
  - If both games share a platform with different IDs, shows an explicit warning and requires confirming the merge (`allow_same_platform_conflict=true`).
  - After merging, notifies the parent library view to refresh so the losing card disappears immediately and the surviving card reflects the combined totals.
- [x] **No database migration required** — reuses existing `services/game_merge.py` tables and logic.

### Out of scope
- Undo / unmerge UI (users can take a backup via `next-game backup` before irreversible edits).
- Automatic/scheduled duplicate detection or bulk merging.
- Changing how automatic IGDB matching uses `game_merge.conflicts()`.

---

## 3. Architectural considerations

| Decision | Option A | Option B | Chosen | Reason |
|---|---|---|---|---|
| Merge engine | New SQL merge code | Reuse `services/game_merge.py` | B | Already reconciles sources, playtime snapshots, Switch play days, reviews, feedback, recommendations, wishlists, and rollups |
| Same-platform ID conflict | Always allow silently | Return `409` unless `allow_same_platform_conflict=true` | B | Prevents accidental deletion of distinct editions while letting the user knowingly merge split trophy lists |
| Endpoint placement | New router | Existing `backend/api/library.py` | B | Scoped to a user's own library and uses the same auth/cache helpers |
| Winner selection | Always keep opened modal game | Let user swap keep vs. merge in dialog | B | Lets the user keep whichever entry has the better title/metadata/IGDB match |

---

## 4. Implementation plan

### Phase 1 — Backend merge endpoint + frontend Merge dialog
- `backend/schemas.py` — add `LibraryMergeRequest` (`loser_game_id`, `winner_game_id`, `allow_same_platform_conflict: bool = False`).
- `backend/api/library.py` — add `POST /{steam_id}/merge` with conflict check (`409`), `game_merge.merge()`, cache invalidation, and `UserGameRead` response.
- `frontend/lib/api.ts` — add `mergeLibraryGames(steamId, payload)`.
- `frontend/components/MergeGameDialog.tsx` — search picker, swap keep/merge direction, side-by-side summary, explicit conflict confirmation, submit + error handling.
- `frontend/components/GameDetailModal.tsx` — add subtle **"Merge duplicate"** trigger (library games only) that opens `MergeGameDialog` and notifies parent on completion.
- `frontend/app/(app)/library/page.tsx` — reload library/stats on merge callback.

**Test plan**:
- Backend integration: `backend/tests/integration/api/test_library_merge.py` (happy path, same ID rejected, missing game 404, conflict returns 409 without flag, conflict merges when `allow_same_platform_conflict=true`).
- Frontend unit: `frontend/tests/unit/components/MergeGameDialog.test.tsx` (search filter, swap winner/loser, conflict warning confirmation, cancel/submit).

---

## 5. Open questions

- None.

---

## 6. Change log

| Date | Change |
|---|---|
| 2026-12-29 | Spec drafted and moved to `in-progress` for Phase 1 (manual merge API + UI reusing `services/game_merge.py`). |
| 2026-12-30 | Follow-up safety, split/unlink, and undo shipped in `specs/merge-safety-and-undo.md` (PRs #484–#489). |
