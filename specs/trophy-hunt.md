# Spec: Trophy Hunt

> **Status**: `approved`
> **Area**: `full-stack`
> **Last updated**: 2026-12-31

---

## 1. Problem / motivation

Games can only have one lifecycle status (`backlog`, `playing`, `played`, `paused`, or `abandoned`). That breaks down when a player finishes a game's story or main campaign—or even earns the base Platinum—but keeps going back to clean up remaining trophies, achievements, or DLC sets (for example, *Ghost of Tsushima* after finishing the main story while still chasing DLC trophies). Marking the game as `Playing` misrepresents the story progress and distorts Continue Playing / Auto-Pause signals, while marking it `Played` hides active completion goals with no way to track or surface them.

**Trophy Hunt** solves this as an **orthogonal flag** alongside `status`—just like `is_favorite`. Any game can be `Played + Trophy Hunt`, `Playing + Trophy Hunt`, or `Paused + Trophy Hunt` without changing its lifecycle status, affecting Auto-Pause, or altering recommendation logic. Players pick a goal (`Base Game` or `Full 100%`), pin active hunts at the top of `/achievements`, and filter them quickly in `/library`.

---

## 2. Requirements

### Must-have
- [ ] A game can be toggled into or out of **Trophy Hunt** independently of `status` (status is never overwritten, locked, or unlocked when toggling Trophy Hunt).
- [ ] When **Trophy Hunt** is on, the user can choose a goal: **`Base Game`** (`"base"`) or **`Full 100%`** (`"full"`).
- [ ] Turning **Trophy Hunt** off clears the goal (`None`); turning it on without specifying a goal defaults to `"full"`.
- [ ] Invalid goal values are rejected by the backend with HTTP `422`.
- [ ] **Trophy Hunt** is strictly orthogonal to `status`, Auto-Pause, `compute_auto_status()`, and the recommender pipeline — none of those are changed.
- [ ] `GET /api/achievements/hub` returns an `active_hunts` list containing all non-hidden games with `trophy_hunting = True` for the current user, sorted closest-to-100% first (`completion_pct` descending), including `trophy_hunt_goal`, remaining achievement/trophy count, and `platform`.
- [ ] In **`GameDetailModal`**, a compact **Trophy Hunt** toggle sits right beside **Favorite**, and reveals a **`Base Game` / `Full 100%`** goal selector when enabled.
- [ ] On **`/achievements`**, an **Active Trophy Hunts** horizontal shelf appears right beneath `AchievementHighlightStrip` and above the 3-column game grid. It auto-hides when there are `0` active hunts, shows games sorted closest-to-100%, and displays the goal pill and remaining count.
- [ ] On **`/library`**, a **`Trophy Hunt <count>`** filter pill sits right beside **`Favorites`**, and hunted games show a subtle **Hunt** badge in the **card body** (never overlaid on the cover image, preserving WCAG 1.4.11).

### Nice-to-have
- [ ] Optional completion celebration/toast or automatic prompt to turn off Trophy Hunt once a game reaches 100% for the chosen goal.
- [ ] Showing the **Active Trophy Hunts** shelf on the Dashboard as a quick-jump widget.

### Out of scope
- Adding a 6th `status` value (e.g., `"trophy_hunting"`).
- Changing Auto-Pause rules, `compute_auto_status()`, or recommender ranking/filtering.
- Automatically toggling `trophy_hunting` on or off during sync.
- Dedicated Trophy Hunt CRUD endpoints outside the existing `PATCH /api/library/game/{game_id}` and `GET /api/achievements/hub`.
- Tracking per-achievement checklists or custom trophy notes inside a hunt.
- Nintendo Switch games having completion percentages (Switch has no achievement system; if marked for Trophy Hunt, Switch games are excluded from `active_hunts` on `/achievements` because the hub only tracks achievement-bearing platforms).

---

## 3. Architectural considerations

| Decision | Option A | Option B | Chosen | Reason |
|---|---|---|---|---|
| Data model | Add a 6th `status` value | Orthogonal `trophy_hunting` boolean + nullable `trophy_hunt_goal` on `UserGame` | B | Lets a game be `Played + Trophy Hunt`, `Playing + Trophy Hunt`, or `Paused + Trophy Hunt` without touching `status_locked`, Auto-Pause, or recommender logic. Mirrors `is_favorite`. |
| Goal storage | Separate lookup table / enum | `String(16)` nullable (`"base"` or `"full"`, `None` when off) | B | Matches the existing string-column pattern on `UserGame` (`status`), works identically on SQLite and Postgres, and avoids extra joins. |
| Goal normalization | Client must always send valid goal on toggle | Server normalizes: `None` when `trophy_hunting=False`; default `"full"` when `trophy_hunting=True` without a goal; reject invalid values with `422` | B | Keeps the API forgiving for simple toggles while guaranteeing clean database state. |
| API surface | New `/api/trophy-hunts` router | Extend `UserGameRead` / `UserGameUpdate` (`PATCH /api/library/game/{game_id}`) + add `active_hunts` to `GET /api/achievements/hub` | B | Reuses existing auth, cache invalidation (`library_changed`), and hub data fetching with zero extra round trips. |
| `GameCard` badge placement | Overlay badge on cover image | Subtle **Hunt** badge in the card body | B | Preserves the existing WCAG 1.4.3 / 1.4.11 contrast rule documented in `GameCard.tsx` (badges stay on the dark card background, not overlaid on covers). |
| `/achievements` shelf placement | Inside the 3-column grid or sidebar | Pinned horizontal shelf beneath `AchievementHighlightStrip` and above the 3-column grid; auto-hides when empty | B | Keeps active hunts prominent without crowding summary cards or showing an empty placeholder when unused. |

### Constraints & security notes
- **Single-user / cross-user scoping**: Both `PATCH /api/library/game/{game_id}` and `GET /api/achievements/hub` already scope queries to `UserGame.user_id == user.id`. `active_hunts` must enforce the same scoping and exclude `UserGame.hidden.is_(True)`.
- **Cache invalidation**: Updating `trophy_hunting` or `trophy_hunt_goal` on `PATCH /api/library/game/{game_id}` goes through the existing `library_changed(user.id)` call.
- **Database parity**: Migration `0085_trophy_hunt.py` (`down_revision = "0084"`) must provide clean `upgrade()` and `downgrade()` that work on both PostgreSQL and SQLite (using `server_default=sa.text("false")` / `"false"` cleanly and `batch_alter_table` on downgrade, matching `0084_achievements_hub_data.py`).
- **Orthogonality**: Do not touch Auto-Pause, Recommender, or `compute_auto_status()`.

### Acceptance scenarios (product language)
- **Toggling Trophy Hunt keeps status intact**:
  - *WHEN* a player opens a game marked **Played** and turns **Trophy Hunt** on, *THEN* the game stays **Played** and its hunt goal defaults to **Full 100%**.
- **Switching hunt goal**:
  - *WHEN* a player switches an active hunt's goal from **Full 100%** to **Base Game**, *THEN* the updated goal is saved and reflected on the **Active Trophy Hunts** shelf.
- **Turning Trophy Hunt off**:
  - *WHEN* a player turns **Trophy Hunt** off, *THEN* the hunt goal is cleared and the game disappears from the **Active Trophy Hunts** shelf and the **Trophy Hunt** filter in Library.
- **Active Trophy Hunts shelf on `/achievements`**:
  - *WHEN* the player has active hunts, *THEN* a horizontal **Active Trophy Hunts** shelf appears right beneath the highlights strip and above the 3-column game grid, sorted closest-to-100% first, showing each game's goal pill and remaining count.
  - *WHEN* the player has no active hunts, *THEN* the **Active Trophy Hunts** shelf is hidden completely.
- **Library filter pill and card badge**:
  - *WHEN* the player views **`/library`**, *THEN* a **`Trophy Hunt <count>`** pill appears beside **`Favorites`**, showing only hunted games when selected.
  - *WHEN* a game has **Trophy Hunt** enabled, *THEN* its library card displays a subtle **Hunt** badge in the card body (not overlaid on the cover image).

---

## 4. Implementation plan

Each phase is one focused PR. **Never mix phases in a single PR.**

### Phase 1 — Backend migration `0085`, schema & API

**Goal**: Add `trophy_hunting` and `trophy_hunt_goal` storage, validate/normalize updates on `PATCH /api/library/game/{game_id}`, and expose `active_hunts` in `GET /api/achievements/hub`.

**Changes**:
- `backend/alembic/versions/0085_trophy_hunt.py` — new migration with `down_revision = "0084"`.
  - Add `trophy_hunting` (`Boolean`, `nullable=False`, `server_default=sa.text("false")` / `"false"`).
  - Add `trophy_hunt_goal` (`String(length=16)`, `nullable=True`).
  - Clean `downgrade()` dropping both columns via `op.batch_alter_table("user_games")` for SQLite/Postgres parity.
- `backend/models.py` — add `trophy_hunting` (`Column(Boolean, nullable=False, default=False, server_default=text("false"))`) and `trophy_hunt_goal` (`Column(String(16), nullable=True)`) on `UserGame`.
- `backend/schemas.py`:
  - Define `VALID_TROPHY_HUNT_GOALS = {"base", "full"}` (or `Literal["base", "full"]`).
  - Add optional `trophy_hunting: Optional[bool] = None` and `trophy_hunt_goal: Optional[str] = None` to `UserGameUpdate`.
  - Add `trophy_hunting: bool = False` and `trophy_hunt_goal: Optional[str] = None` to `UserGameRead`.
  - Add `ActiveTrophyHunt` schema (with `game_id`, `user_game_id`, `name`, `steam_appid`, `header_image`, `igdb_cover_url`, `platform`, `console_platform`, `trophy_hunt_goal`, `achievements_unlocked`, `achievements_total`, `remaining_count`, `completion_pct`, `base_unlocked`, `base_total`, `dlc_unlocked`, `dlc_total`) and `active_hunts: List[ActiveTrophyHunt] = []` on `AchievementsHubResponse`.
- `backend/api/library.py` — in `update_user_game` (`PATCH /api/library/game/{game_id}`):
  - Reject any non-null `trophy_hunt_goal` not in `{"base", "full"}` with HTTP `422`.
  - When `trophy_hunting` is explicitly set to `False`, normalize `ug.trophy_hunting = False` and `ug.trophy_hunt_goal = None`.
  - When `trophy_hunting` is explicitly set to `True`, set `ug.trophy_hunting = True` and set `ug.trophy_hunt_goal` to the provided goal, or keep existing goal if already valid, else default to `"full"`.
  - When only `trophy_hunt_goal` is sent (without `trophy_hunting`): if `ug.trophy_hunting` is `True`, update it (or reject/ignore cleanly when `trophy_hunting` is `False` — normalize `ug.trophy_hunt_goal = None` if `not ug.trophy_hunting`).
  - Do **not** modify `status`, `status_locked`, `compute_auto_status()`, Auto-Pause, or recommender code.
- `backend/api/achievements.py` — in `get_achievements_hub`:
  - Build `active_hunts` from non-hidden `UserGame` rows where `ug.trophy_hunting` is `True` (and matching the eligible achievement-bearing platform source; respect optional `platform` query filter if set, or keep aligned with the hub view).
  - Compute `remaining_count` for the active goal: when `trophy_hunt_goal == "base"` and `base_total > 0`, use `max(base_total - base_unlocked, 0)` and base completion % for sorting; otherwise use `max(ach_total - ach_unlocked, 0)` and overall `completion_pct`.
  - Sort `active_hunts` by `completion_pct` descending (closest to 100% first), tie-breaking by `remaining_count` ascending and `name` ascending.
  - Ensure `remaining_count` is `0` when all achievements/trophies for the goal are unlocked.

**Test plan**:
- Migration: `upgrade()` from `0084` → `0085` adds `trophy_hunting` (non-null, default `False`) and `trophy_hunt_goal` (nullable); existing rows default to `trophy_hunting=False` and `trophy_hunt_goal=None`; `downgrade()` back to `0084` cleanly removes both columns and leaves `user_games` intact.
- Integration (`PATCH /api/library/game/{game_id}`):
  - Turning `trophy_hunting=True` without a goal defaults `trophy_hunt_goal` to `"full"` and leaves `status` and `status_locked` untouched (tested on `played`, `playing`, and `paused` games).
  - Turning `trophy_hunting=True` with `trophy_hunt_goal="base"` stores `"base"`.
  - Updating `trophy_hunt_goal` from `"full"` to `"base"` while `trophy_hunting` is already `True` updates the goal without changing `status`.
  - Turning `trophy_hunting=False` clears `trophy_hunt_goal` to `None` even if a goal was passed in the same payload.
  - Passing an invalid `trophy_hunt_goal` (e.g., `"platinum"`, `"dlc"`, `""`) returns HTTP `422`.
  - Sending `trophy_hunt_goal="base"` when `trophy_hunting=False` keeps `trophy_hunt_goal` as `None`.
- Integration (`GET /api/achievements/hub`):
  - Returns `active_hunts` containing only non-hidden games with `trophy_hunting=True`.
  - Orders `active_hunts` by completion % descending (closest to 100% first).
  - Includes accurate `trophy_hunt_goal`, `remaining_count`, and `platform` for each entry (including `"base"` vs `"full"` remaining counts).
  - Excludes hidden games and games belonging to another user (cross-user scoping).
  - Returns an empty `active_hunts: []` when no games are hunted.
- Regression: Existing Auto-Pause, `compute_auto_status()`, and recommender tests remain green and untouched.

---

### Phase 2 — Frontend UI

**Goal**: Surface Trophy Hunt controls in `GameDetailModal`, the pinned **Active Trophy Hunts** shelf on `/achievements`, and the **Trophy Hunt** filter pill + subtle **Hunt** card badge on `/library`.

**Changes**:
- `frontend/types/index.ts`:
  - Add `TrophyHuntGoal = "base" | "full"`.
  - Add `trophy_hunting?: boolean` and `trophy_hunt_goal?: TrophyHuntGoal | null` to `UserGame`.
  - Add `ActiveTrophyHunt` interface and `active_hunts: ActiveTrophyHunt[]` to `AchievementsHubResponse`.
- `frontend/components/GameDetailModal.tsx`:
  - Track `localTrophyHunting` and `localTrophyHuntGoal` in the existing batched auto-save (`TrackedFields` / `saveFields` / `PATCH /api/library/game/{game_id}`) so changes persist cleanly without affecting `localStatus` or `statusLocked`.
  - Render a compact **Trophy Hunt** toggle button right beside **Favorite**.
  - When **Trophy Hunt** is on, render a compact **`Base Game` / `Full 100%`** goal selector right alongside/beneath the toggle.
  - Never change the game's `status` when toggling Trophy Hunt or switching its goal.
- `frontend/components/achievements/ActiveTrophyHuntsShelf.tsx` (new small component):
  - Renders a horizontal scrollable shelf of active hunts.
  - Auto-hides (returns `null`) when `hunts.length === 0`.
  - Each card shows the game title/cover, platform glyph, goal pill (`Base Game` or `Full 100%`), completion % bar, and remaining count (e.g., `3 left`). Clicking opens `GameDetailModal` via the page's existing `onOpen` handler.
- `frontend/app/(app)/achievements/page.tsx`:
  - Render `ActiveTrophyHuntsShelf` right beneath `AchievementHighlightStrip` and **above** the 3-column game grid.
  - Wire clicking a hunt card to `handleOpenGame(hunt.game_id)` so toggling Trophy Hunt off inside the modal refreshes the hub and removes it immediately.
- `frontend/components/FilterBar.tsx`:
  - Extend `FilterState` with `trophy_hunt_only: boolean`.
  - Add optional `trophyHuntCount?: number` prop.
  - Render a **`Trophy Hunt <count>`** filter pill right beside **`Favorites`**.
  - Selecting `Trophy Hunt` filters to hunted games (and works cleanly alongside search/sort/platform filters).
- `frontend/app/(app)/library/page.tsx`:
  - Add `trophy_hunt_only: false` to `DEFAULT_FILTERS`.
  - Compute `trophyHuntCount` from `allGames` (`allGames.filter((g) => Boolean(g.trophy_hunting)).length`).
  - Filter `visibleGames` by `Boolean(g.trophy_hunting)` when `filters.trophy_hunt_only` is `true`.
  - Pass `trophyHuntCount` to `FilterBar`.
- `frontend/components/GameCard.tsx`:
  - When `userGame.trophy_hunting` is `true`, render a subtle **Hunt** badge in the **card body** (on the dark card background, respecting WCAG 1.4.3 / 1.4.11 — **never** overlaid on the cover image).

**Test plan**:
- Unit (`GameDetailModal.test.tsx`):
  - **Trophy Hunt** toggle appears beside **Favorite**.
  - Turning it on reveals the **`Base Game` / `Full 100%`** goal selector, sends `{ trophy_hunting: true, trophy_hunt_goal: "full" }` (or defaults cleanly), and leaves `status` unchanged.
  - Switching goal sends `{ trophy_hunting: true, trophy_hunt_goal: "base" }`.
  - Turning it off hides the goal selector and sends `{ trophy_hunting: false, trophy_hunt_goal: null }`.
- Unit (`ActiveTrophyHuntsShelf.test.tsx` / `achievements/page.test.tsx`):
  - Shelf does not render when `active_hunts` is empty.
  - Shelf renders beneath `AchievementHighlightStrip` and above the 3-column game grid when `active_hunts` is non-empty.
  - Cards appear in API order (closest-to-100%), displaying the goal pill (`Base Game` / `Full 100%`) and remaining count.
  - Clicking a card calls `onOpen` with the game's `game_id`.
- Unit (`FilterBar.test.tsx` / `library/page.test.tsx`):
  - **`Trophy Hunt <count>`** pill renders right beside **`Favorites`** with the accurate count.
  - Clicking the pill filters the displayed library games to only those with `trophy_hunting: true`.
- Unit (`GameCard.test.tsx`):
  - Renders a subtle **Hunt** badge in the card body when `trophy_hunting: true`.
  - Does **not** render the **Hunt** badge when `trophy_hunting` is `false` or omitted.
  - Badge is located inside the card body container, not inside the cover image wrapper.

---

## 5. Open questions

None blocking Phase 1 or Phase 2 implementation.

---

## 6. Change log

| Date | Change | Author |
|---|---|---|
| 2026-12-31 | Initial approved spec for orthogonal Trophy Hunt (Phase 1 backend `0085` + API, Phase 2 frontend UI) | spec-writer |
