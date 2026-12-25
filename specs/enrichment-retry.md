# Spec: Game details that never finish loading

> **Status**: `done`
> **Area**: `full-stack`
> **Last updated**: 2026-12-25

---

## 1. Problem / motivation

A game's detail view shows grey placeholders for the subtitle, play-time
estimates and IGDB rating until both lookups (IGDB and HowLongToBeat) have been
*attempted*. A lookup that returns "no match" is stamped and settles. A lookup
that **raises** (network error, scraper change, bad row) is not stamped, and
nothing records that it failed. So:

- the hourly background jobs pick the same failing games again every run, and
  because the batch is the first N rows, a few permanently failing games can
  hold back everything behind them;
- the on-demand lookup that runs when a game is opened reports `error` once and
  forgets it, and answers `cooldown` (with no game) for 30 seconds after any
  attempt, so the open detail view is left with placeholders;
- the detail view has no time limit: placeholders stay until the modal is
  closed, however long the lookup takes, and never say why.

Result: a game can sit "loading" for hours with no explanation and no way to
see or retry it.

## 2. Requirements

### Must-have
- [ ] Each game records how many times each lookup (IGDB, HowLongToBeat) failed,
      when the next attempt is allowed, and the kind of the last error
      (exception class name only, never a message, URL or key).
- [ ] Failed lookups back off (15 min, 1 h, 4 h, 12 h). The fifth failure gives
      up: the lookup is stamped as attempted, so the game settles as "details
      not available" and no job picks it up again by itself.
- [ ] A rate-limit wait is not a failure: it does not count as an attempt.
- [ ] Background jobs skip games waiting for their next attempt, put never-tried
      games first, and roll back the session after a failure so one bad row
      does not poison the batch.
- [ ] The on-demand lookup follows the same rules, always returns the current
      game (also when it answers `cooldown`), and reports `retry_later` or
      `gave_up` per lookup.
- [ ] A game's read model says whether its lookup is `ok`, `retrying` or
      `gave_up`.
- [ ] One call resets a game so it is tried again from scratch (used by the
      detail view and the command line).
- [ ] The detail view stops showing placeholders after 20 seconds and says in
      plain words what is going on, with a Retry button.
- [ ] `next-game data enrichment status` lists games that are retrying, gave up or
      found no match; `next-game data enrichment retry <game>` retries one.

- [x] "Gave up" is not permanent: `next-game data enrichment retry` or the Try again button asks again, resetting only the lookup that failed or never settled (a hand-linked match is never re-matched; the command line resets both because it names the game). The manual `recheck_unmatched_task` skips games given up on after errors. A reset is allowed once per game per minute.

### Out of scope
- Slow library, stats and platforms endpoints (another thread).
- Reviews for one game (PR 422).
- Changing how matches are scored.

## 3. Architectural considerations

| Decision | Option A | Option B | Chosen | Reason |
|---|---|---|---|---|
| Where state lives | columns on `games` | new `enrichment_attempts` table | A | one row per game and source, always read together with the game; additive migration |
| Give-up marker | new status column | stamp `*_enriched_at` and keep the error | B | every existing reader (details state, jobs, recommender) already treats a stamped game as attempted |
| Error text | message | exception class name | B | messages can carry URLs or tokens |

Migration `0076` adds six nullable or defaulted columns to `games`. It is
additive; the downgrade drops them.

## 4. Implementation plan

### Phase 1 — Backend retry cap, stored state, retry call
`services/enrichment_state.py`, migration `0076`, background jobs, on-demand
endpoint, read model, `POST /api/catalog/retry-enrichment/{id}`.

### Phase 2 — Detail view
Placeholders give up after 20 s with an explanation and a Retry button.

### Phase 3 — Command line
`next-game data enrichment status|retry`, with help, example and docs.

## 5. Testing strategy
Unit tests for the state rules, job tests for skipping and rollback, endpoint
tests for the response shape, component tests for the timeout, bats tests for
the command and its help.

## 6. Change log

| Date | Change | Author |
|---|---|---|
| 2026-12-25 | Spec written | Claude |
| 2026-12-25 | Phases 1-3 built: retry cap and stored state (migration 0076), detail view timeout with Try again, `next-game enrichment status\|retry` | Claude |
