# Spec: Year wrap-up

> **Status**: `in-progress`
> **Area**: `full-stack`
> **Last updated**: 2026-12-24

---

## 1. Problem / motivation

At the end of a year the library holds a lot of history that nothing in the app
tells back: how many games were played across platforms, which one took the
most time, what was finished, which old favourites came back. A wrap-up page
shows that as one scrollable page of 12 cards that can also play as a tap-through
story. Every card has to be honest about what the stored data can and cannot say:
a card whose data is missing says so instead of showing an invented number.

The approved prototype (a design file kept with the project, not in this
repository) shows the layout. This spec covers what the data allows today and
what is added in later phases.

---

## 2. Requirements

### Must-have
- [ ] One page of 12 cards, also playable as story cards (tap or arrow keys, pause).
- [ ] No pie or donut charts: bars, a word cloud and a calendar only.
- [ ] Platforms: PlayStation, Xbox, Steam, Nintendo. A game on several platforms counts once.
- [ ] Nintendo: games always count; hours only for titles that report them.
- [ ] Each card reports a state: `available`, `partial`, `no_data` or `needs_data`, with a one-line note saying why.
- [ ] Hours that are lifetime totals are labelled as such. They are never shown as "hours in the year".
- [ ] Xbox Mythic achievements are not counted (the card says "not counted yet", `mythic.status` is `not_counted`). Nothing is guessed. See year-wrap-up-truthful-data.md.
- [ ] The wrap-up honours a platform filter and never includes hidden games.

### Nice-to-have
- [x] Image export of the story and poster sizes (Phase 3, without cover art).

### Out of scope
- Fetching new data from platforms (achievement-detail backfill, Nintendo daily summaries). Those are separate specs.
- Sharing to a public URL. Images are saved on the device only.

---

## 3. Architectural considerations

| Decision | Option A | Option B | Chosen | Reason |
|---|---|---|---|---|
| Where cards are computed | In the browser from the library list | One backend endpoint | B | One place holds the rules and the tests; the page only draws. |
| Card payload | One typed schema per card | A common envelope (`id`, `status`, `note`, `data`) with typed data on the client | B | The set of cards changes often; the envelope stays stable. |
| Which games count as "played in the year" | Lifetime playtime above zero | Evidence dated inside the year (last played, an achievement unlock, a completion) | B | Lifetime playtime says nothing about the year. |
| Hours | Show lifetime totals as year hours | Leave year hours empty until weekly snapshots exist | B | The snapshot table is built separately (playtime snapshots). Phase 2 reads it. |
| Caching | Redis like `/stats` | None | None | One user, one query pass; add a cache only if it is slow. |

Dated evidence available today: `UserGameSource.last_played`, `UserGame.last_played`,
`UserGame.completed_at`, and `UserGameAchievement.unlocked_at`. Release year and
genres come from the enriched `Game` row.

Endpoint: `GET /api/wrap-up?year=YYYY&platforms=steam,xbox,playstation,nintendo`.

---

## 4. Implementation plan

### Phase 1 — Cards whose data exists today
**Goal**: the endpoint and the page/story shell, for every card the stored data supports.

**Changes**:
- `backend/services/wrap_up.py` — pure card builders plus one assembler.
- `backend/api/wrap_up.py` — the endpoint; `backend/schemas.py` — response envelope.
- `frontend/app/(app)/wrap-up/` — page, cards, story mode; reached from a link on the Stats page.

**Cards in Phase 1**
| # | Card | State today |
|---|---|---|
| 1 | Total hours | `needs_data` until snapshots exist, then `partial` from the first snapshot (Phase 2) |
| 2 | Games played across platforms | `available` |
| 3 | Top game | `partial` (lifetime hours) |
| 4 | Most played, top 10 | `partial` (lifetime hours) |
| 5 | Welcome back | `partial` (from achievement unlock dates; "first unlock", not first played) |
| 6 | What you like to play | `partial` (games with no reported hours count as one hour) |
| 7 | Platinum, Mythic, Steam 100% | `partial`; Mythic `not_counted` |
| 8 | Play calendar and streak | `partial` (days with a dated event) |
| 9 | Rhythm | `partial` (weekday only; hour of day needs session times) |
| 10 | New vs classic | `available` |
| 11 | Ratings | `available` or `no_data` |
| 12 | Player type | `partial` (rules that need rhythm data stay off) |

**Test plan**: unit tests on each builder (empty, partial, full), integration tests
on the endpoint (platform filter, hidden games, year bounds); frontend unit tests
for card states and story navigation.

### Phase 2 — Snapshot-based cards
Hours in the year (growth between weekly snapshots, shown per month, never from lifetime totals; a game counts from its second snapshot, a drop keeps the older baseline, and a month with no pair of snapshots is unknown, not zero; the card stays "needs new data" until a pair exists in the year) and Switch play days in the calendar, read from `playtime_snapshots` and `switch_play_days`. Playtime-based streaks and top-game hours for the year stay on the list for later, once there is more history.

### Phase 3 — Image export
Story (1080 × 1920) and poster (1080 × 1350) PNGs, drawn on a canvas in the browser and saved by the browser's own download. Nothing is uploaded and no dependency is added.

- The account name is left off by default. A switch on the page turns it on; only then is the account read.
- Only cards that are `available` or `partial` are drawn. `needs_data` and `no_data` cards are left out, never shown as real numbers. Mythic never appears.
- The headline is hours in the year only when snapshots produced them; otherwise it is the games count. Lifetime hours are labelled "all-time" (see specs/year-wrap-up-truthful-data.md), and counted year hours are labelled "at least".
- The platform bar splits by games, not hours. The finished-games total is the distinct count from the card, and long lines are fitted or wrapped inside the image.
- Cover art is not drawn yet: store CDNs do not allow canvas reads, which would block saving. A later step could fetch covers through the backend.

---

## 5. Open questions

- [ ] Player-type thresholds are starting values to tune on a real year.
- [ ] Days are cut at midnight UTC because stored times are UTC; a local-time setting would need the owner's time zone.
- [ ] The year picker offers the current and two previous years.

---

## 6. Change log

| Date | Change | Author |
|---|---|---|
| 2026-12-24 | Initial spec, phase 1 | Claude |
| 2026-12-24 | Phase 2: hours from snapshots, Switch play days in the calendar | Claude |
| 2026-12-24 | Review fixes: 100% dated by last unlock, platform filter covers achievements, completion date counts as evidence | Claude |
| 2026-12-24 | Phase 3: story and poster image export, name off by default | Claude |
