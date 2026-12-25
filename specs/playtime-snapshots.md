# Spec: Weekly playtime snapshots

> **Status**: `approved` (owner approved recording snapshots, 2026-12-24); the Switch hours rule in section 2 is the owner's decision
> **Area**: `backend`
> **Last updated**: 2026-12-24

Feeds the year wrap-up (`design/wrap-up/` in the project files). Nothing in the app reads these rows yet; this spec is only about recording them.

---

## 1. Problem / motivation

Every platform reports playtime as a **lifetime total per game**. The app keeps only the latest total, so it cannot say how many hours were played in a given month or year, which weeks were busy, or which days were played. A wrap-up that shows "hours this year", a monthly chart, a play calendar or streaks needs a history, and a history can only be recorded going forward: every week without a snapshot is a week missing for good.

---

## 2. Requirements

### Must-have
- [ ] A new table `playtime_snapshots` holds one row per user, game, platform and week: the lifetime minutes, the two-week minutes, the last-played time and when the platform was last synced.
- [ ] A weekly job on the existing scheduler records the current week for every user. Each manual platform sync (Xbox, PlayStation, Switch) and the daily Steam sync also refresh the current week's row for that platform, so a week is never stale because a manual sync happened after the weekly run.
- [ ] Idempotent: running it again in the same week updates that week's row and never adds a second one. A row for a past week is never changed.
- [ ] Additive migration (new table only), tested upgrade and downgrade, no existing table or row touched.
- [ ] No invented numbers. A platform that does not report minutes records null, never 0. Nothing is back-filled into this table (see section 3).
- [ ] Switch records the game and last-played time but **no minutes** (owner decision: games only, no Nintendo hours in the wrap-up).
- [ ] Local only, no personal data in the public repository, removable with one command, and part of every database backup.
- [ ] A merge of two library games moves the snapshot rows of the removed game onto the kept one (where both have the same week and platform, the kept game's row stays).

### Nice-to-have
- [ ] A read helper that turns two snapshots into "minutes played between" (used by the wrap-up, not by this change).

### Out of scope
- The wrap-up page and its endpoint.
- A per-day play log. Only Switch can supply one (see section 3) and the owner chose games-only for Switch.
- Back-filling rows for weeks before the first snapshot.
- An on/off switch. Deleting the history is the privacy control; the rows are numbers and dates, not text.

---

## 3. What history can be recovered, per platform

Checked against the sync code (`api/steam.py`, `services/xbox.py`, `services/psn.py`, `services/nintendo.py`) and the stored models. What each platform gives us is below. The live-account behaviour of Switch retention is marked as unconfirmed.

| Platform | Minutes | Dated events | Verdict |
|---|---|---|---|
| Steam | Lifetime total and the last two weeks, per game. No per-day or per-month figures. | Achievement unlock times (`unlocktime`), fetched per game on demand and stored in `user_game_achievements.unlocked_at`. | Hours history only from the first snapshot. Unlock dates are real and already stored for the games fetched so far. |
| Xbox | Lifetime minutes, and some titles report none. | Achievement unlock times for every synced title (`timeUnlocked`), stored on each sync. | Same. Unlock dates are the only dated history. |
| PlayStation | Lifetime play duration per title. | Trophy earned dates, fetched per game on demand and stored. | Same. Platinum dates are already used for `completed_at`. |
| Switch | The sync sums per-day figures into one total per game and keeps only the latest day. How far back the service returns days is not confirmed here. | Last-played date only. | The one platform with real per-day figures, which the sync currently discards. Not recorded, by owner choice. |

**Xbox rarity tiers (the "Mythic" tier).** The sync reads only `name`, `description`, `lockedDescription`, `progressState` and `progression.timeUnlocked` from the achievements response, and stores none of the rarity fields the service may send. Whether the response carries a Mythic marker for our account is **not verified** (no live account is reachable from the build environment). It needs one real response from the owner's account before a "Mythic count" can be promised. Until then the wrap-up can count only what is stored: completed games (100%) and PlayStation platinum trophies.

**Consequences.**
- Hours per month and per year are exact only from the first snapshot onward. Before it, the wrap-up can show only "hours in games played this year" (lifetime total of games with a last-played date in the year), and must say so.
- Dated events (achievements and trophies with a real unlock time) can fill a calendar or a monthly chart as **event-based** activity, shown as achievement days, never converted to hours. They are read from `user_game_achievements` at the time the wrap-up is built. No synthetic snapshot rows are written, so nothing in this table is estimated.
- The first snapshot of each game is a baseline: its lifetime total cannot be split by week.
- Steam's two-week figure lets the first snapshot say how many minutes were played in the 14 days before it, which is real data and is stored in `playtime_2weeks`.

---

## 4. Architectural considerations

| Decision | Option A | Option B | Chosen | Reason |
|---|---|---|---|---|
| Granularity | One row per game and platform per week | One row only when a total changes | A | Simple to read and to reason about idempotence. About 1,000 games over 52 weeks is about 52,000 small rows a year, negligible. Games never played are skipped. |
| Key | `(user_id, game_id, platform, week_start)` | Per source row id | A | Survives a source being deleted and re-created by a sync. |
| Week | ISO week, Monday date in UTC (`week_start`) | The sync timestamp | A | Makes "this week" a plain key, so reruns update instead of adding. |
| When rows are written | Weekly job only | Weekly job plus after each platform sync | Both | Manual syncs would otherwise leave a week with stale values. Same function either way. |
| Several copies on one platform | Sum known minutes | Keep one per format | Sum | Physical copies carry no synced minutes, so a sum does not double count in practice. Null when no copy reports minutes. |

**Security and privacy.** The table holds game ids, minutes and dates only: no names, notes or text. It is a normal table, so `next-game backup`, `backup restore` and `backup wipe` already cover it. `next-game playtime-history delete` removes it all. Snapshots never leave the machine and no exported image carries them.

**Table `playtime_snapshots`**

| Column | Type | Notes |
|---|---|---|
| `id` | integer, primary key | |
| `user_id` | integer, foreign key to `users`, delete cascades | |
| `game_id` | integer, foreign key to `games`, delete cascades | Merges move rows first (see Phase 1). |
| `platform` | string(20) | Same values as `UserGameSource.platform`. |
| `week_start` | date, not null | Monday of the week, UTC. |
| `playtime_minutes` | integer, null | Lifetime total. Null when the platform reports none, always null for Switch. |
| `playtime_2weeks` | integer, null | Steam only today. |
| `last_played` | datetime, null | |
| `synced_at` | datetime, null | When the platform was last synced, so the wrap-up can say how fresh a number is. |
| `recorded_at` | datetime, not null | When this row was last written. |

Unique `(user_id, game_id, platform, week_start)`; index `(user_id, week_start)`.

**Retention.** Kept until deleted by the owner. The history is the product, so there is no automatic pruning.

---

## 5. Implementation plan

### Phase 1 — Table, recorder and weekly job

**Goal**: Rows are recorded every week and after each sync, safely and repeatably.

**Changes**:
- `backend/alembic/versions/0072_playtime_snapshots.py`, `backend/models.py` — the table.
- `backend/services/playtime_snapshots.py` — `week_start_for(moment)`, `record_week(db, user, platform=None, now=None)`, `snapshot_counts(db, user)`, `delete_all(db, user)`.
- `backend/tasks/sync_tasks.py`, `backend/tasks/celery_app.py` — `record_playtime_snapshots_task`, scheduled weekly (Monday 06:30 UTC, after the 06:00 Steam sync), and a call at the end of each platform sync.
- `backend/services/game_merge.py` — move rows to the kept game; on a clash the kept game's row stays.

**Test plan** (written first):
- Unit: week key for edge days (Sunday, Monday, year boundary); first run writes one row per played source; second run in the same week changes nothing; a later week adds rows; past rows untouched; unknown minutes stay null; Switch minutes stay null; never-played games skipped; two copies on one platform sum; one platform's run leaves others alone; merge moves rows and resolves a conflict.
- Migration: upgrade creates the table, existing rows elsewhere intact, downgrade removes only this table.
- Task: weekly task records for every user; a failing sync still records nothing partial.

### Phase 2 — Command line

**Goal**: The owner can see and delete the history.

**Changes**:
- `backend/services/playtime_history_cli.py` and `scripts/next-game` — `next-game playtime-history status|delete`, with help and an example in the same change.

**Test plan**: CLI unit tests (counts, `--yes` required to delete, delete removes only snapshots); bats tests for the help text and the typed confirmation.

### Phase 4 — Unlock-date fetch (owner approved 2026-12-24)

**Goal**: Older Steam and PlayStation games gain real unlock dates without stressing either platform.

**Design**:
- Tables `unlock_backfill_state` (one row per user) and `unlock_backfill_marks` (one row per game copy dealt with), migration 0074, additive.
- Candidates: Steam and PlayStation copies with at least one unlock counted and no achievement detail stored yet, most recently played first. Xbox is skipped (its sync stores dates already).
- A scheduler tick every ten minutes does nothing until the owner runs `start`. Each tick fetches at most 5 games, 3 seconds apart, only between 01:00 and 06:00 UTC unless started with `--anytime`.
- Steam calls use the background lane of the shared request budget. PlayStation copies wait while the shared PlayStation window is above 40 requests (the ceiling is 100), and are skipped, with a note and no attempt counted, while the sign-in is missing or expired.
- A game is given up on after 3 real answers of "no achievements". A failed call (network, rate limit, expired sign-in) uses no attempt; the game waits 6 hours and is tried again, however many nights that takes. 3 empty or failed fetches in a row end the tick early.
- `pause` keeps the place and `resume` continues; `stop` ends the run and keeps the marks, so a later `start` continues with the rest. A pause or stop takes effect before the next game.
- `status` prints counts and state words only. Notes and logs never hold a token, a game name or exception text.

**Test plan** (written first): candidate selection and order, marks and attempt limits, start/pause/resume/stop, quiet hours, batch size, pause during a batch, early end on failures, PlayStation budget and sign-in handling, background lane pass-through, scheduler tick, migration up and down, command line output, bats tests for the command and its help.

### Later phases (proposed, not started, need the owner's go-ahead)

- **Phase 3 — Switch play days (built, owner approved 2026-12-24).** Keep one row per game per day the Switch service reports, with no minutes, so a calendar and streaks can include Switch while hours stay games-only. Changes the Switch import, which today sums the days and drops them.
- **Phase 4 — One-time achievement-detail backfill** (built, see below). Steam and PlayStation unlock dates are stored only for games fetched on demand or at 100%. `next-game unlock-dates start|pause|resume|stop|status` fetches the rest slowly in the background.
- **Phase 5 — Xbox rarity.** Store the rarity tier per achievement once a real response shows where it lives.

---

## 6. Open questions

- [ ] Switch daily figures: if the owner later wants a Switch calendar or hours, the sync would need to keep the per-day figures it now sums. Not planned.
- [ ] After a merge, a kept game with several copies on one platform sums them from the next week, so "minutes between snapshots" can show one jump. The wrap-up should treat a jump on the merge week as unreliable.
- [ ] Does the Xbox achievements response carry a Mythic marker? Needs one real payload.
- [ ] How far back the Switch service returns daily figures is unconfirmed until tested with a real paired console.

---

## 7. Change log

| Date | Change | Author |
|---|---|---|
| 2026-12-24 | Initial spec, approved by the owner for recording | Claude |
| 2026-12-24 | Phase 3 built: table `switch_play_days` (migration 0073, ids and dates only, no minutes), days kept by the Switch import, moved on game merge, covered by `playtime-history status` and `delete` | Claude |
| 2026-12-24 | Phase 4 designed and built after the owner's go-ahead | Claude |
