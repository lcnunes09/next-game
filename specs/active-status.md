# Spec: Active — what you are playing right now

> **Status**: `review`
> **Area**: `full-stack`
> **Last updated**: 2026-12-17

---

## 1. Problem / motivation

`Playing` does not mean "playing right now". `compute_auto_status()` marks a game `playing` as soon as it has any playtime and is not at 100% achievements, so it reads as "started and not finished". On the owner's library 84 of 259 games are `playing`, while only 5 were last played in the past 7 days (3 in the past day). The result is that the purple "playing" glow on a card, the Playing tab and the Playing count all describe a backlog of half-played games, and there is no way to see what the player is actually opening this week.

An **Active** state answers that: games the player opened or played in the last 7 days.

---

## 2. Requirements

### Must-have
- [ ] A game is **Active** when its most recent `last_played` across all of its sources is within the last 7 days (rolling, UTC). Hidden games are excluded, like every other library figure.
- [ ] Active is computed when read, never stored, so it cannot go stale and needs no expiry job.
- [ ] The library API returns an `active` boolean on every library entry.
- [ ] The library has an **Active** filter tab with a count, and a dedicated **Active this week** shelf above the filters that is hidden when nothing is active.
- [ ] The glow border on a card follows Active, not Playing.
- [ ] The Active tab appears for existing users without any migration of their saved visible-status list.

### Nice-to-have
- [ ] Stats' "Recently Active" card uses the same 7-day definition and says so.
- [ ] The Continue Playing lane on For You ranks Active games first.

### Out of scope
- Changing how `playing`, `played`, `backlog`, `paused` or `abandoned` are assigned. They stay as they are.
- A stored `active` value in `user_games.status`, a migration, or a background expiry task.
- Tracking launches the platforms do not report.

---

## 3. Architectural considerations

| Decision | Option A | Option B | Chosen | Reason |
|---|---|---|---|---|
| How Active is represented | A new stored `status` value, set by sync | A value derived from `last_played` at read time | B | A stored value must be expired after 7 days (a scheduled job), collides with `status_locked`, and the recommender reads `status` in dozens of places that would each need to learn a fifth auto state. A derived flag is always correct and needs no migration |
| Relationship to `playing` | Replace `playing` | Orthogonal | B | A finished (`played`) or paused game can be replayed this week; Active is about recency, `playing` is about progress |
| Where the 7-day cut is applied | SQL (`hybrid_property`) | Python on the already-loaded rows | Python in the schema; SQL for the stats count | The library endpoint already loads every row; one comparison per row costs nothing, and stats needs a single `COUNT` in SQL |
| Filter placement | Separate control | Extra tab in the status row | Extra tab | One place to filter by "state"; it is cross-cutting (matches any status), which the UI labels |

### Signal quality by source

| Source | `last_played` | Notes |
|---|---|---|
| Steam | `rtime_last_played`, updated when the game is launched, even with 0 recorded minutes | Best signal; covers offline and Deck play |
| Xbox / PSN | Platform's last-played or last trophy/title activity | Good enough for a 7-day window |
| Nintendo Switch | Day granularity | Fine for 7 days |
| Manually added copy | Never set | Cannot be Active until a sync reports it |

Of 259 games, 119 carry a `last_played`; 5 fall in the window, so the shelf stays short.

---

## 4. Implementation plan

### Phase 1 — Backend: the `active` flag

**Goal**: every library entry says whether it is Active, and stats count them.

**Changes**:
- `backend/services/activity.py` — `ACTIVE_WINDOW_DAYS = 7` and `is_active(last_played, now)`, naive values treated as UTC.
- `backend/schemas.py` — `active: bool` on `UserGameRead`, computed from `last_played`.
- `backend/api/stats.py` — `active_count` in `LibraryStats` (hidden games excluded).

**Test plan**:
- Unit: just inside and just outside the window; a null `last_played`; a naive and an aware timestamp.
- Integration: `GET /api/library` returns `active` true for a game played 2 days ago and false for 10 days ago; stats ignore hidden games.

### Phase 2 — Frontend: tab, shelf and card

**Goal**: Active is visible where the player looks.

**Changes**:
- `frontend/types/index.ts`, `frontend/lib/statuses.ts` — `active` on `UserGame`; an Active entry in the filter config that matches on the flag, not on `status`.
- `frontend/components/FilterBar.tsx`, `frontend/app/(app)/library/page.tsx` — Active tab with count; **Active this week** shelf above the filter bar.
- `frontend/components/GameCard.tsx` — glow border on `active`.
- Settings → Categories — Active listed, visible by default; a saved list without it still shows it.

**Test plan**:
- Unit: the filter matches by flag and not status; the shelf hides at zero; the glow follows `active`; a saved visible-status list from before this change still shows the tab.
- E2E: library with two active games shows the shelf and the tab count; a mobile screenshot of the shelf.

### Phase 3 — Stats alignment (optional)

**Goal**: "Recently Active" on Stats and "Active" in the library agree.

**Changes**: `frontend/app/(app)/stats/page.tsx` shows `active_count` as "Active this week", replacing the 2-week `playtime_2weeks` count.

---

## 5. Open questions

For the owner to decide before Phase 1:

1. **Window**: rolling 7 days (recommended) or the calendar week?
2. **Glow**: move it from Playing to Active (recommended — 5 cards instead of 84), or keep it on Playing and give Active its own marker?
3. **Where the shelf lives**: at the top of Library above the filters (recommended: it is where the player already lands). Alternatives are a section on For You next to Continue Playing, or a card on Stats.
4. **Stats card**: switch "Recently Active" (2 weeks of Steam playtime) to the same 7-day Active count in Phase 3?
5. **Existing "Playing" tab**: keep it as-is (recommended) or rename it to something like "In progress" now that it no longer means "right now"?

---

## 6. Change log

| Date | Change |
|---|---|
| 2026-12-17 | Spec drafted from a request for an Active state (games opened or played in the last 7 days) and a dedicated section for it. Status `review`; no code written. |
