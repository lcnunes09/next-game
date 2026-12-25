# Spec: Year wrap-up, truthful data

> **Status**: `approved` (owner decisions recorded 2026-12-25, section 5)
> **Area**: `full-stack`
> **Last updated**: 2026-12-25

Extends `specs/year-wrap-up.md`. Rule: the wrap-up shows only what the stored data can truthfully support. Where it cannot, the approach changes.

---

## 1. Problem / motivation

An audit of the twelve cards and the player types against the stored data found cards that show lifetime figures as if they were for the year, evidence days presented as play days, a fixed "Complete" word that does not depend on the data, and bar charts that can render with no bars. Hours in the year do not exist before the weekly snapshots started (2026-12-24). Time of day is not stored anywhere.

---

## 2. Requirements

### Must-have
- [x] Each card reports `basis` (`measured`, `dated_evidence`, `lifetime`, `none`), `covered`, `total` and `floor`; the badge text is computed from them, never a fixed word. "Complete" appears only for a `measured` card with at least 90% coverage.
- [ ] A card below its sample floor shows a plain "not enough data yet" line, not a chart.
- [x] Every card has a one-line "how this is counted" text, also used in exported images.
- [ ] Lifetime hours are labelled "all-time". No card says "this year" for a lifetime number, including the achievement totals on the completion card.
- [ ] No hours-in-the-year headline for a year without snapshot coverage; the card says when tracking began.
- [ ] Calendar and rhythm are named for what they measure ("days with a sign of play"), shown only with enough evidence days, and never claim time of day.
- [ ] Player types: Night Owl is removed; locked types are not listed on the card; Trend Chaser and Explorer use game counts; Regular and Weekend Warrior use evidence weeks and evidence days with floors; the fallback is renamed so it does not claim a measurement; hand-set statuses are labelled as such.
- [ ] Bars render with a visible height whenever the value is above zero (test checks rendered height).
- [x] The Steam "recently played" fallback no longer writes the sync day as a last-played day.
- [ ] A "tie" in best weekday says no day stands out.
- [x] Any new command of the command line tool is in `next-game help` with an example.

### Nice-to-have
- [ ] Achievements per month and a most active month chart.
- [x] Snapshot `last_played` counted as evidence so a past year stays correct.


### Also approved (owner, 2026-12-25)
- [ ] A play-change log: on each sync, one row per game and platform whose lifetime minutes grew (user, game, platform, date observed, minutes gained, days since the last check). Ids, minutes and dates only; no back-fill; removable with the existing `playtime-history delete`; part of backups; Switch records no minutes. A day counts as a play day only when the gap since the last check is 2 days or less; otherwise it is "played between X and Y".
- [ ] Daily scheduled Xbox and PlayStation syncs, inside the existing PlayStation request budget and off during quiet hours.
- [x] A time zone setting (Settings > Profile; `users.time_zone`, migration 0078). Days and weekdays are computed in the owner's zone from stored timestamps (unlock and last-played times); Switch play days are already dates and stay as they are. Default UTC until set. The calendar and rhythm notes name the zone. Only play days use it: which games count as played this year, and the weekly snapshot weeks (Monday, UTC), still follow UTC.

### Out of scope
- Time of play. No platform API in use provides it.
- Any invented or estimated figure.

---

## 3. Architectural considerations

| Decision | Option A | Option B | Chosen | Reason |
|---|---|---|---|---|
| Badge | Fixed word per card type | Computed from basis and coverage | B | A word that ignores the data misleads. |
| Where coverage is computed | In the browser | In `services/wrap_up.py` with the card | B | One place holds the rules and the tests. |
| Top game for a year without year hours | Lifetime hours, labelled all-time | Most days with a sign of play | A (owner to confirm) | Always known; the label keeps it honest. |
| Taste cloud weights | Lifetime hours with a one-hour floor | Number of games | B | The one-hour floor invented a weight. |

Evidence and its limits per platform are in the project's audit note; the spec keeps the rules.

Sample floors: bar charts 5 items; ratings average 3 ratings; calendar 20 evidence days over 6 weeks; rhythm 30 evidence days; comebacks 2 games; word cloud 8 games with genres.

---

## 4. Implementation plan

### Phase 1 — Fix what is visibly wrong
Empty bars (with a rendered-height test), the weekday tie, relabelling lifetime numbers, removing the Mythic row and the time-of-day note.

### Phase 2 — Coverage and the badge
Envelope fields, computed badge, floors, "how this is counted" lines, and a read-only `next-game data wrap-up-coverage [year]` command that prints counts only (with help and an example).

### Phase 3 — Player types
Changes listed in section 2. Finisher counts games marked Played by hand plus games the app set to Played because every achievement was earned; the two counts are kept apart and named in the reason. Dropped counts hand-set statuses only.

### Phase 4 — Hours for the year
Remove the 2026 headline, use Steam's two-week figure for its first snapshot, read snapshot `last_played`, stop the Steam fallback day.

### Phase 5 — New data (approved)
Play-change log, daily Xbox and PlayStation syncs, time zone setting. Hours by month then come from the log and snapshots; the wrap-up reads both and labels the basis. As built: a month takes the larger of the log and the weekly checks (each is a floor, and the log may start mid-month); a month with no rows is not counted, never zero; a log row whose window began in an earlier month is reported as unplaced hours and sits in no month; a partly covered year shows only months the log touches, with no year total; months follow the owner's saved time zone (the day a change was seen and the day its window began are cut with the same helper), and the card names the zone.

### Phase 6 — Optional
Xbox rarity probe (prints field names and a count only). Status 2026-12-25: the title history has an account total and a per-title flag with no date, their meaning is unverified, and the first run could not see unlocked achievements; the card says "not counted yet" until the fixed probe is re-run, achievements per month, most active month.

**Test plan**: tests first. Unit tests per builder for below floor, at floor and full coverage; badge text from numbers; frontend tests for bar height, badge and floor lines; bats for the new command's help.

---

## 5. Decisions (owner, 2026-12-25)

- Hours for 2026: no "hours this year" headline; the card says tracking began on 24 December. Decided yes.
- Top game and top ten: labelled all-time hours for 2026; ranked by year hours from 2027. Decided yes.
- Play-change log: approved.
- Night Owl dropped; Mythic dropped from the card until the probe answers. Decided yes.
- Badge computed from coverage ("12 of 14 games"), charts only with enough data; the sample floors in section 3 stand as the starting values, to tune on a real year. Decided yes.
- Daily Xbox and PlayStation syncs: approved. Time zone setting: approved.

Still open: the shorter wording for "dated sign of play" in pages and images (builder uses "days with a sign of play").

---

## 6. Change log

| Date | Change | Author |
|---|---|---|
| 2026-12-25 | Initial draft from the data audit | Claude |
| 2026-12-25 | Owner decisions recorded, play-change log, daily syncs and time zone added, approved | Claude |
| 2026-12-25 | Phase 2 finished: `basis`, `floor` (`need`/`have`) and `how_counted` on every card; `covered` and `total` stay inside `coverage`; the command lives in the `data` group | Claude |
| 2026-12-25 | Time zone setting built; its scope (play days only) written down | Claude |
