# Spec: Actively Playing & Auto-Pause

> **Status**: `done`
> **Area**: `full-stack`
> **Last updated**: 2026-12-29

---

## 1. Problem / motivation

`Playing` does not mean "playing right now". `compute_auto_status()` marks a game `playing` as soon as it has any playtime and is not at 100% achievements, so it reads as "started and not finished". On the owner's library of 334 games, 128 are `playing` while only 5 were played in the last 7 days, 9 were played 8–60 days ago, 109 were untouched for more than 60 days, and 5 have no `last_played` date at all.

This spec turns that single bloated list into a clean three-tier lifecycle:
1. **Actively Playing** — games played within a configurable recent window (default `7` days), derived at read time.
2. **Playing** — games started and not finished that haven't gone stale.
3. **Auto-Paused** (opt-in, **off** by default for new installs/forks) — unlocked `playing` games untouched for at least `X` months (optionally only when another non-hidden game was played within that same window), while leaving undated games untouched and visually highlighted for manual triage.

---

## 2. Requirements

### Must-have
- [x] **Actively Playing (derived, never stored):**
  - A non-hidden game is `active` when its `last_played` is within the last `active_window_days` days (rolling, UTC; default `7`, range `1–90`).
  - Computed at read time so it never goes stale, needs no expiry job, and works across any status (a replayed `played` game can still be Active).
  - Returned as `active: bool` on `UserGameRead` and counted as `active_count` (+ `active_window_days`) on `LibraryStats`.
- [x] **Opt-in Auto-Pause settings on `user_profile`:**
  - `auto_pause_enabled: bool` — default `false` (off for new users/forks; owner enables locally in Settings).
  - `auto_pause_months: int` — default `2`, range `1–24` (approximated as `months * 30` days).
  - `auto_pause_require_other_game: bool` — default `true` ("only pause if another non-hidden game was played within the last `auto_pause_months` months", preventing a gaming hiatus from pausing everything).
  - `active_window_days: int` — default `7`, range `1–90`.
- [x] **Safe auto-pause semantics:**
  - Never touches hidden games or manually locked games (`status_locked = true`).
  - Auto-paused games keep `status_locked = false`, so picking a game back up automatically resumes `playing` on the next sync, and turning auto-pause off restores unlocked auto-paused games without touching manually paused ones.
  - Unlocked `playing` games with `last_played IS NULL` are **never** auto-paused; instead they expose `auto_pause_skipped_no_date: bool = true` while `auto_pause_enabled` is on so the UI can highlight them for manual review.
  - Runs immediately on Settings save (`PATCH /api/profile`) and `POST /api/library/recalculate-statuses`, at the end of every platform sync (Steam, Xbox, PSN, Switch), and once daily via Celery Beat.
- [x] **Neutral `paused` score in the recommender:**
  - `status == "paused"` contributes `0.0` (neutral) instead of `-1.0` in `recommender/features.py:calculate_implicit_score`.
  - `'paused'` is removed from negative training labels (`label = 0`) in `recommender/hybrid.py` so pausing a game never teaches the ranker that the user disliked it.
- [x] **Preview endpoint:**
  - `GET /api/profile/auto-pause-preview` (with optional query-param overrides) reports `would_pause`, `would_resume`, `skipped_no_date`, `active_count`, and `has_recent_other_game` without mutating any rows.
- [x] **Settings UI (Phase 2) & Library / Stats UI (Phase 3):**
  - **Activity & Auto-Pause** card under Settings → Profile with live preview counts before saving.
  - **Actively Playing** filter tab with count, top shelf on `/library` (hidden at zero), card glow moved from `playing` to `active`, and Stats "Recently Active" aligned to `active_window_days`.
  - Undated `Playing` warning banner with "Show only these" toggle, subtle "No play date" card badge, and one-line note in `GameDetailModal`.

### Out of scope
- Changing how `backlog` or `played` are assigned.
- Storing `active` as a database column or adding a new `user_games.status` value.
- Hardcoding owner preferences into defaults or migrations (defaults remain `auto_pause_enabled = false`).

---

## 3. Architectural considerations

| Decision | Option A | Option B | Chosen | Reason |
|---|---|---|---|---|
| Actively Playing storage | Stored `status` value with expiry job | Derived `active` bool at read time | B | Always accurate when `active_window_days` changes, never collides with `status_locked`, and lets replayed `played` games appear as Active |
| Auto-pause locking | Set `status_locked = true` | Keep `status_locked = false` | B | Playing a paused game again automatically resumes `playing`; turning auto-pause off restores auto-paused rows without touching manually paused ones |
| "Already playing another game" window | `active_window_days` (7d) | `auto_pause_months` (60d) | B | Switching games anytime during the pause window counts, avoiding false hiatus suppression if the player took a 10-day break |
| Undated `playing` games (`last_played IS NULL`) | Auto-pause them | Leave untouched + flag `auto_pause_skipped_no_date` | B | No play date means unknown recency; flagging lets the user triage them explicitly instead of silently misclassifying |
| `paused` recommender weight | `-1.0` / negative label | `0.0` (neutral) / excluded from negative labels | B | Pausing often means "not gripping right now", not dislike; abandoned/low ratings remain negative signals |
| Default for new installs/forks | Enabled (`true`) | Disabled (`false`) | B | Auto-pause mutates statuses; new users should opt in explicitly while the owner sets `YES / 2 months / YES / 7 days` in Settings |

---

## 4. Implementation plan

### Phase 1 — Backend preferences, migration, auto-pause engine & neutral `paused`

**Goal**: Persist the 4 settings on `user_profile`, implement the auto-pause and activity-flag engine, expose preview/flag/count API fields, wire sync & daily Beat triggers, and make `paused` neutral in the recommender.

**Changes**:
- `backend/models.py` & `backend/alembic/versions/0081_activity_and_auto_pause.py` — add `auto_pause_enabled`, `auto_pause_months`, `auto_pause_require_other_game`, `active_window_days` to `user_profile`.
- `backend/services/activity.py` — `ActivitySettings`, `is_active`, `is_skipped_no_date`, `has_recent_game`, `should_auto_pause`, `apply_auto_pause`, `preview_auto_pause`, `attach_activity_flags`.
- `backend/schemas.py` — add `active` & `auto_pause_skipped_no_date` on `UserGameRead`, `active_count` & `active_window_days` on `LibraryStats`, the 4 settings on `UserProfileUpdate`/`UserProfileRead`, and `AutoPausePreviewRead`.
- `backend/api/library.py` — attach activity flags to all `UserGameRead` responses and run `apply_auto_pause` inside `recalculate_statuses`.
- `backend/api/profile.py` — persist/validate settings, trigger `apply_auto_pause` + cache invalidation on change, add `GET /api/profile/auto-pause-preview`.
- `backend/api/stats.py` — bump cache prefix to `stats:v7:`, compute `active_count` and `active_window_days`.
- `backend/tasks/sync_tasks.py` & `backend/tasks/celery_app.py` — run auto-pause after Steam/Xbox/PSN/Switch syncs and add daily `apply_auto_pause_daily_task` (`08:00 UTC`).
- `backend/recommender/features.py` & `backend/recommender/hybrid.py` — make `paused` neutral (`0.0`) and exclude `'paused'` from negative ranker labels.

**Test plan**:
- Unit: `backend/tests/unit/services/test_activity.py` and updated `backend/tests/unit/recommender/test_features.py`.
- Integration: `backend/tests/integration/api/test_activity.py`.

### Phase 2 — Settings UI (`Activity & Auto-Pause` card)

**Goal**: Let the user configure all 4 settings in Settings → Profile with live preview counts before saving.

**Changes**:
- `frontend/lib/api.ts` — extend `UserProfile`, add `getAutoPausePreview()`.
- `frontend/components/settings/ActivitySettingsCard.tsx` — toggles, numeric inputs with validation, live preview line.
- `frontend/app/(app)/settings/tabs/ProfileTab.tsx` — mount card above Game Statuses.

**Test plan**:
- Unit: `frontend/tests/unit/components/ActivitySettingsCard.test.tsx`.

### Phase 3 — Library UI & Stats alignment

**Goal**: Surface **Actively Playing** and undated `Playing` games clearly in the library and align Stats.

**Changes**:
- `frontend/types/index.ts`, `frontend/lib/statuses.ts` — add `active` and `auto_pause_skipped_no_date`, add Actively Playing filter config visible by default even with existing saved `localStorage` lists.
- `frontend/components/FilterBar.tsx`, `frontend/app/(app)/library/page.tsx` — Actively Playing tab with count, top shelf (hidden when 0), undated `Playing` banner + "Show only these" toggle.
- `frontend/components/GameCard.tsx`, `frontend/components/GameDetailModal.tsx` — move active glow to `active`, show subtle "No play date" badge and modal note for skipped games.
- `frontend/app/(app)/stats/page.tsx` — align "Recently Active" with `active_count` / `active_window_days`.

**Test plan**:
- Unit + E2E for tab/shelf/glow, undated banner/filter/badge, and Stats alignment.

### Phase 4 — Compact horizontal Actively Playing card (Option A)

**Goal**: Differentiate the **Actively Playing** shelf visually from the portrait library grid below while removing redundant metadata.

**Changes**:
- `frontend/components/ActiveGameCard.tsx` — compact horizontal card (`3:4` cover thumbnail, title with matching `title` attribute, owned platform glyphs, compact playtime/HLTB/progress row, and smart progress bar: achievements → HLTB story progress → recency fallback). Omits redundant `"Playing"` badge, genres, release-platform chips, and cover action overlays.
- `frontend/app/(app)/library/page.tsx` — render `ActiveGameCard` inside the Actively Playing shelf (`grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-3`).

**Test plan**:
- Unit: `frontend/tests/unit/components/ActiveGameCard.test.tsx` and updated `frontend/tests/unit/app/library-active.test.tsx`.
- E2E + a11y: full pre-push Playwright + axe WCAG 2.1 AA gate.

---

## 5. Open questions

- None; all design decisions were agreed on 2026-12-29.

---

## 6. Change log

| Date | Change |
|---|---|
| 2026-12-17 | Spec drafted from a request for an Active state (games opened or played in the last 7 days) and a dedicated section for it. Status `review`; no code written. |
| 2026-12-29 | Revised with opt-in Auto-Pause settings (off by default; configurable months + require-other-game guard), configurable `active_window_days`, unlocked auto-pause semantics, undated-game highlight flag, neutral `paused` recommender scoring, preview endpoint, and 3-phase rollout. Status set to `in-progress` for Phase 1. |
| 2026-12-29 | Completed Phase 1 (PR #464), Phase 2 (PR #466), and Phase 3 (Library Actively Playing tab/shelf/glow, undated Playing banner/filter/badge/modal note, Stats alignment, and cross-platform Game Statuses copy). Status set to `done`. |
| 2026-12-29 | Added Phase 4: compact horizontal `ActiveGameCard` (Option A) with smart progress bar fallback (achievements → HLTB story progress → recency) for the Actively Playing shelf. Status remains `done`. |
