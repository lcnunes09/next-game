# Spec: Year wrap-up, truthful data

> **Status**: `draft` (waiting for the owner's decisions in section 5)
> **Area**: `full-stack`
> **Last updated**: 2026-12-25

Extends `specs/year-wrap-up.md`. Rule: the wrap-up shows only what the stored data can truthfully support. Where it cannot, the approach changes.

---

## 1. Problem / motivation

An audit of the twelve cards and the player types against the stored data found cards that show lifetime figures as if they were for the year, evidence days presented as play days, a fixed "Complete" word that does not depend on the data, and bar charts that can render with no bars. Hours in the year do not exist before the weekly snapshots started (2026-12-24). Time of day is not stored anywhere.

---

## 2. Requirements

### Must-have
- [ ] Each card reports `basis` (`measured`, `dated_evidence`, `lifetime`, `none`), `covered`, `total` and `floor`; the badge text is computed from them, never a fixed word. "Complete" appears only for a `measured` card with at least 90% coverage.
- [ ] A card below its sample floor shows a plain "not enough data yet" line, not a chart.
- [ ] Every card has a one-line "how this is counted" text, also used in exported images.
- [ ] Lifetime hours are labelled "all-time". No card says "this year" for a lifetime number, including the achievement totals on the completion card.
- [ ] No hours-in-the-year headline for a year without snapshot coverage; the card says when tracking began.
- [ ] Calendar and rhythm are named for what they measure ("days with a sign of play"), shown only with enough evidence days, and never claim time of day.
- [ ] Player types: Night Owl is removed; locked types are not listed on the card; Trend Chaser and Explorer use game counts; Regular and Weekend Warrior use evidence weeks and evidence days with floors; the fallback is renamed so it does not claim a measurement; hand-set statuses are labelled as such.
- [ ] Bars render with a visible height whenever the value is above zero (test checks rendered height).
- [ ] The Steam "recently played" fallback no longer writes the sync day as a last-played day.
- [ ] A "tie" in best weekday says no day stands out.
- [ ] Any new command of the command line tool is in `next-game help` with an example.

### Nice-to-have
- [ ] Achievements per month and a most active month chart.
- [ ] Snapshot `last_played` counted as evidence so a past year stays correct.
- [ ] Play-change log and scheduled Xbox and PlayStation syncs (owner decision).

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
Envelope fields, computed badge, floors, "how this is counted" lines, and a read-only `next-game wrap-up-coverage` command that prints counts only (with help and an example).

### Phase 3 — Player types
Changes listed in section 2.

### Phase 4 — Hours for the year
Remove the 2026 headline, use Steam's two-week figure for its first snapshot, read snapshot `last_played`, stop the Steam fallback day.

### Phase 5 — Optional new data
Play-change log, scheduled syncs, Xbox rarity probe, achievements per month. Each needs the owner's approval first.

**Test plan**: tests first. Unit tests per builder for below floor, at floor and full coverage; badge text from numbers; frontend tests for bar height, badge and floor lines; bats for the new command's help.

---

## 5. Open questions

- [ ] Hours for 2026: no headline number (recommended) or all-time hours labelled?
- [ ] Top game for 2026: all-time hours labelled (recommended) or most days with a sign of play?
- [ ] Approve the play-change log? Allow daily Xbox and PlayStation syncs?
- [ ] A time zone setting for days and weekdays instead of midnight UTC?
- [ ] Night Owl: drop (recommended) or replace with an achievements-by-hour card?
- [ ] Mythic: drop from the card until a real response has been checked?
- [ ] Are the sample floors acceptable?

---

## 6. Change log

| Date | Change | Author |
|---|---|---|
| 2026-12-25 | Initial draft from the data audit | Claude |
