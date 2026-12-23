# Spec: Sync visibility

> **Status**: `done` — Phases 1, 1b and 2 are built and shipped
> **Area**: `full-stack`
> **Last updated**: 2026-12-23

---

## 1. Problem / motivation

After the first sign-in the owner cannot tell what the app is doing with the
library. Three things are invisible:

- **Did the import finish?** `GET /api/library/sync-status` returns only
  `status`, `game_count`, `last_sync_at` and `error`, and only for Steam. The
  Library page shows just "Last sync: <date>" once an import exists.
- **Which sources synced?** Xbox, PlayStation and Nintendo link flows exist,
  but nothing on the Library page says which of them are connected, synced or
  broken.
- **Are details still loading?** After a sync, genres and play-time estimates
  (from IGDB and HowLongToBeat) are fetched in the background and can take a
  long time. The only counts today are catalog-wide (`/api/dataset/...`), which
  say nothing about the owner's own library.

A quiet screen looks the same as a broken one. A private Steam profile is the
most likely first failure, and today it can end as a silent, empty "success".
The first five minutes decide whether the owner trusts the app, so the app
must say what is happening and, on failure, what to do next.

The UX design (recommendations, exact copy, accessibility checklist) is done
and approved by the owner. This spec translates it into requirements and PRs;
it does not redesign it.

---

## 2. Requirements

### Must-have (PR 1)
- [x] **Source list.** The Library page shows a "Library sources" card with one
      chip per store: Steam, Xbox, PlayStation, Nintendo Switch. Each chip has
      an icon and a word (Synced with game count, Syncing, Needs attention, Not
      connected), never colour alone.
- [x] **Details progress.** While details load, the card shows "Loading game
      details: N of M" with a progress bar, where N and M count only the
      owner's library (not the whole catalogue). The line disappears when done.
- [x] **Friendly words.** The UI says "details". The words "IGDB" and
      "HowLongToBeat" never appear on screen.
- [x] **Plain-language errors with one next step**, using the approved copy
      (for example "Steam can't see your games" with a Try again button; "Xbox
      needs you to sign in again" with a Reconnect button).
- [x] **Private Steam profile.** A Steam sync that finds no games because the
      profile is private ends in a clear error (`steam_profile_private`), not a
      silent empty success.
- [x] **Live refresh.** The card refreshes every few seconds while any source is
      syncing or details are loading, and stops polling when everything is idle.
- [x] **Link to other accounts.** The card always shows a short, visible link
      "Manage accounts" to Settings, Platforms tab (`/settings?tab=platforms`).
      A Not connected chip links to the same place.
- [x] **Collapsible card.** (Replaced by the hide toggle in Phase 1b-1; the text below is the original wording.) The whole card has a Collapse / Show sources button
      (`aria-expanded`, `aria-controls`). The collapsed or expanded choice is
      remembered per browser in `localStorage`, same pattern as
      `frontend/lib/statuses.ts`. With no remembered choice the card is
      expanded. A remembered collapse holds while syncing or loading details,
      but a source that needs attention opens the card by itself without
      storing anything (the remembered collapse applies again once the problem
      clears). Pressing Collapse while an error shows collapses it until the
      set of failing sources changes or the page reloads. The card collapses
      on its own only after the "ready" notice is dismissed (PR 2). The collapsed form still shows a
      one-line summary and any error.
- [x] **Announcements.** One `role="status"` region announces milestones only
      (started, finished, failed), never every count tick.
- [x] **Design system additions.** `Progress` gets an `indeterminate` variant
      and `Card` gets a `tone` variant (success, danger), each with a unit test.
- [x] **Reduced motion.** With `prefers-reduced-motion`, there is no shimmer,
      spinner rotation, sliding bar or count-up; a static bar and text instead.
- [x] **Accessibility.** The Library page passes the axe WCAG 2.1 AA scan in
      every card state; all controls work by keyboard and show `FOCUS_RING`.

### Must-have (PR 2)
- [x] **Ready notice.** A one-time, dismissible notice: "Your library is ready.
      940 games from Steam. ..." (two copy variants: details still loading, or
      all done). Dismissing it moves focus to the card heading and collapses
      the card to "All sources synced".
- [x] **Per-card placeholders.** A game card whose details are not loaded shows
      a fixed-height shimmer placeholder plus screen-reader text "Details
      loading", so nothing moves when details arrive.
- [x] **Per-game details state** on each library row (pending, ready,
      unavailable) so the cards know when to show the placeholder.

### Nice-to-have
- [ ] Per-source "Sync now" buttons inside the card.

### Out of scope
- Redesigning the card, copy or layout (the approved design is the source).
- Changing how or how fast IGDB/HowLongToBeat enrichment runs
  (`specs/enrichment-rate-limiting.md`).
- Fixing sync problems themselves, apart from the private-profile error code.
- Moving "notice dismissed" to the database (see `specs/multi-user.md`).
- Catalog-wide dataset progress in Settings (unchanged).

### Owner sign-off needed
- This spec (draft to approved) before any code.
- Each PR is reviewed and merged by the owner; PR 2 does not start before PR 1
  is merged.

---

## 3. Architectural considerations

| Decision | Option A | Option B | Chosen | Reason |
|---|---|---|---|---|
| Delivery | One PR | Two PRs | B | PR 1 gives the information; PR 2 is polish. Smaller, easier to review (one phase = one PR). |
| Where per-source status comes from | New endpoint | Extend `GET /api/library/sync-status` with a `sources` list | B | One poll, one place; frontend already calls it. Existing `status` field stays for compatibility. |
| Count scope | Reuse catalog-wide `/dataset` counts | New library-scoped counts | B | "312 of 940" must mean the owner's games. |
| User-facing wording | IGDB / HowLongToBeat | "details" | B | Owner approved; users do not know these names. |
| Refresh | Manual reload | Poll every few seconds while busy, stop when idle | B | Owner approved; no wasted requests when idle. |
| Show sources | Only connected | All four, not-connected as neutral chips | B (assumed) | Invites linking; see section 5. |
| Collapse memory | Not remembered | `localStorage` per browser | B | Owner requirement; matches `lib/statuses.ts`. |
| Collapsed card and errors | Remembered collapse always wins | An error opens the card for this view only, nothing stored | B (owner) | A failure must not hide behind a collapsed card; syncing and loading stay quiet. |
| "Notice dismissed" storage | Database | `localStorage` | B (assumed) | Simple for single user; database later in `specs/multi-user.md`. |
| Private profile help | Words only | Link to Steam privacy settings plus steps in words | B (assumed) | Fastest fix, still works if the link breaks. |
| Design system | Hand-write card tint and bar in the page | Add `Card` `tone` and `Progress` `indeterminate` in `components/ui/` | B | Project rule: extend primitives, with a unit test. |

### Backend contract (names only; final shapes in the PR)
- `sources[]`, one per platform: `platform`, `label`, `linked`, `status`
  (`not_connected | syncing | synced | needs_attention`), `game_count`,
  `last_sync_at`, `error_code` (for example `steam_profile_private`,
  `token_expired`), `error_detail`, `action` (what the UI button does, for
  example `retry` or `reconnect`).
- `details` (library-scoped): `total_games`, `details_done`, `hltb_done`,
  `state` (`idle | running | blocked | done`), `blocked_reason`,
  `last_progress_at`.
- PR 2 adds `details_state` per library game row.

### Constraints
- Counts are scoped to the signed-in user's library. No auth change; the route
  keeps its existing session dependencies.
- No raw SQL; use ORM queries. Aggregate counts in one query, not per game.
- Frontend calls go through `lib/api.ts` (`apiFetch`), never `fetch()` in
  components. Styling uses tokens and `components/ui/` primitives only.
- Error text shown to the user is mapped from `error_code`; raw `error_detail`
  is never shown as is.

---

## 4. Implementation plan

### Phase 1 — Status card and progress line (PR 1)

**Goal**: The owner can see, on the Library page, which sources synced, what
failed and why, and how far details loading has got.

**Changes**:
- `backend/api/library.py` — extend `GET /api/library/sync-status` with
  `sources[]` and library-scoped `details` counts; Steam sync returns
  `error_code: steam_profile_private` instead of an empty success.
- `backend/services/sync_state.py` (and a small helper for status mapping) —
  map account state and errors to the per-source status and `error_code`.
- `backend/schemas.py` — response schemas for the new fields.
- `frontend/types/index.ts`, `frontend/lib/api.ts` — typed `SyncStatus`
  additions; status-to-chip mapping helper in `lib/`.
- `frontend/components/` — new library sources card (chips, details progress
  line, error block with one action, "Manage accounts" link, collapse button,
  `role="status"` region).
- `frontend/lib/` — collapse state helpers (`load/save`, like
  `lib/statuses.ts`), expanded by default while busy or failing.
- `frontend/components/ui/progress.tsx` — `indeterminate` variant.
- `frontend/components/ui/card.tsx` — `tone` variant (success, danger).
- `frontend/app/globals.css` — `prefers-reduced-motion` rule for shimmer,
  spinner, sliding bar.
- `frontend/app/(app)/library/page.tsx` — render the card, poll while busy and
  stop when idle; replace the bare "Last sync" line.

**Test plan** (write failing tests first):
- Unit: `Progress` `indeterminate` and `Card` `tone` variants render the right
  classes and ARIA; status-to-chip mapping covers every status and error code
  (text and icon present for each); copy never contains "IGDB" or
  "HowLongToBeat"; collapse helpers read and write `localStorage` and default
  to expanded while syncing or failing; the card shows a one-line summary and
  the error when collapsed; the collapse button toggles `aria-expanded` and
  points `aria-controls` at the body; the "Manage accounts" link points to
  `/settings?tab=platforms` in every state, and a Not connected chip links
  there; polling starts when busy and stops when idle (fake timers).
- Backend integration: new fields present and correctly scoped to the signed-in
  user's library (a second user's games are not counted); one source per
  platform in fixed order; a private Steam profile gives
  `steam_profile_private`; an expired token gives `needs_attention` with
  `token_expired`; `details.state` is `running`, `blocked` and `done` in the
  matching situations; old fields (`status`, `game_count`, `last_sync_at`)
  unchanged.
- E2E / accessibility: axe scan of the Library page in syncing, partly loaded,
  error, ready and collapsed states; keyboard reaches Collapse, action
  buttons and the link; reduced motion shows a static bar.
- Gates: lint, frontend and backend suites, 80% coverage.

### Phase 2 — Ready notice, card placeholders, collapsed form (PR 2)

**Goal**: The screen calms down once the library is ready, and game cards do
not jump when details arrive.

**Changes**:
- `backend/api/library.py`, `backend/schemas.py` — add per-game
  `details_state` to library rows (no migration expected: derived from
  existing enrichment timestamps; confirm during the PR).
- `frontend/` — ready notice (two copy variants, Dismiss, focus moves to card
  heading); dismissed flag in `localStorage`; auto-collapse to "All sources
  synced" only after dismissal; `GameCard` placeholder (fixed height,
  `aria-hidden` shimmer, sr-only "Details loading"). Virtual-scrolling
  geometry must stay intact.

**Test plan**:
- Unit: notice shows once, never again after Dismiss (even after reload);
  card does not auto-collapse before dismissal; collapse after dismissal;
  focus lands on the card heading; placeholder shown for `pending` and
  hidden for `ready`; card height is the same with and without placeholder.
- Backend integration: `details_state` per game for pending, ready and
  unavailable.
- Accessibility: axe scan with notice visible and with placeholders.
- Gates as in Phase 1.

**As built** (reconciled with Phase 1b, which replaced collapse with hide and
removed the "All sources synced" line):
- `details_state` per library row: `pending` until both the genres and the
  play-time lookups were attempted, then `ready` when either found something,
  else `unavailable`. "Not pending" is the same rule `details.details_done`
  counts, so the per-card state and the progress line always agree.
- The notice shows once a source has synced with games and nothing is still
  syncing; it lists each source's count ("940 games from Steam and 212 from
  Xbox.") then "Game details are still loading. You can keep browsing." or
  "All game details are loaded.". Dismissal is stored as
  `ng_ready_notice_dismissed`.
- "Collapse to All sources synced" becomes: with no remembered choice, the
  card does not hide itself while the notice is up; after Dismiss the usual
  quiet rule applies, so a quiet card hides. Focus moves to the card (a
  region named by its heading) when it is still shown, otherwise to the
  hide/show toggle. A remembered choice still wins, and errors still open it.
- The game detail view was left out of Phase 2 and added in a small
  follow-up (see "Phase 2b" below).
- Library cards always reserve the genre row (`min-h-5`); a pending card
  fills it with an `aria-hidden` shimmer plus sr-only "Details loading".
  Catalog cards have no `details_state` and are unchanged.

---

### Phase 2b — Game detail view shows the details state

The game detail view reflects the same per-game `details_state` as the cards.
It keeps its own on-open lookup.

- **Pending:** the genre row and the play-time and rating boxes show a hidden
  shimmer instead of "—", with screen-reader text "Details loading". The
  "Not found" recheck notes stay hidden until the lookups finish.
- **Ready:** shown as before.
- **Unavailable:** with no genres, the view says "No extra details found for
  this game."; the stat boxes keep their "—".
- **No state (catalog, recommendations):** unchanged.
- When the view's own lookup fills the game in while it is open, the state is
  re-derived on the client (`lib/detailsState.ts`, same rule as the backend's
  `game_details_state`), so the loading state clears without a list reload.
- The shimmer and screen-reader text are one shared component
  (`components/DetailsPlaceholder.tsx`), also used by library cards.

---

### Phase 1b — Hide the card, freshness, details message (owner feedback; PRs 1b-1 to 1b-3)

Owner feedback after Phase 1 shipped. Items already shipped: live refresh of
the card and list (#296), chips stay visible when collapsed and the "All
sources synced" line is removed (#297).

**1b-1 — Hide the whole card.**
- The card moves directly under the page header, above the stats.
- An icon-only toggle (chevron, tooltip "Hide sync details" / "Show sync
  details", `aria-expanded`, `aria-controls`) sits right after Sync All and
  replaces the "Collapse" / "Show sources" text button. It hides the whole
  card, chips included; the choice is remembered per browser.
- A hidden card cannot hide a problem: the icon shows a dot while any source
  needs attention or is outdated, and the card reopens by itself on an error
  (owner decision B; the existing acknowledgement logic still applies).
  Syncing and progress never reopen it.
- With no remembered choice the card is hidden once every connected source is
  fresh and nothing is loading, and shown otherwise. A remembered choice wins,
  except for the error rule above.

**1b-2 — Freshness.**
- Each chip shows when its source last synced ("7h ago").
- A source is *outdated* when its last sync is older than 2 days for Steam
  (it syncs nightly, so a miss means something is wrong) or 14 days for Xbox,
  PlayStation and Nintendo Switch (synced by hand only). Never-synced linked
  sources keep their existing `needs_attention` state.
- Outdated is a soft amber state with a "Sync now" action, not an error; it
  counts for the toggle's dot but does not force the card open.
- Thresholds are constants in one place and are computed from the existing
  `last_sync_at` per source (no schema change, no migration).

**1b-3 — "Loading game details is paused" message.**
- Cause: details are filled by hourly jobs (IGDB at :00, HowLongToBeat at :30,
  small batches), but `blocked` fires after 30 minutes without progress, so
  newly synced games show "paused" until the next run.
- Raise `DETAILS_BLOCKED_AFTER` to 3 hours (about two missed runs); start the
  IGDB and HowLongToBeat jobs right after an Xbox, PlayStation or Switch sync;
  reword the paused copy so it never reads as a failure.

## 5. Open questions

- [x] Assumed: show all four sources always, not-connected ones as neutral
      chips, not only connected ones. Confirmed by the owner.
- [x] Assumed: "ready notice dismissed" is stored in `localStorage` (this
      browser only); move to the database for the multi-user beta
      (`specs/multi-user.md`). Confirmed by the owner.
- [x] Assumed: the private Steam profile error links to Steam's privacy
      settings and also explains the steps in words. Confirmed by the owner.
- [x] Does `details_state` need a migration, or can it be derived from the
      existing enrichment timestamps? Decided in PR 2: derived, no migration
      (`game_details_state` in `backend/schemas.py`).
- [x] How long without progress before `details.state` becomes `blocked`?
      Decided in PR 1: 30 minutes without a new details timestamp on the
      user's library while games are still pending (`DETAILS_BLOCKED_AFTER`
      in `backend/services/sync_status.py`).

---

## 6. Change log

| Date | Change | Author |
|---|---|---|
| 2026-12-12 | Initial draft from the approved UX design; added Manage accounts link and collapsible, remembered card as owner requirements | Spec writer |
| 2026-12-12 | Owner confirmed the three assumed defaults and approved the spec; Phase 1 may start | Claude |
| 2026-12-12 | Status set to in-progress; Phase 1 started on `feat/sync-visibility-status-card` | Builder |
| 2026-12-12 | Phase 1 built: `blocked` after 30 minutes without progress; `error_code` derived from the stored error text (no migration); `details_done` counts games with both genres and play-time estimate attempted; linked-but-never-synced non-Steam source is `needs_attention` with `not_synced_yet` | Builder |
| 2026-12-12 | Review fix: an empty Steam result on a never-synced account, or with no local games, ends as `steam_profile_private` whatever `communityvisibilitystate` says (a public profile with private Game details also returns an empty list); an empty result for a library that already has games is not an error | Builder |
| 2026-12-12 | Owner decision B: a source that needs attention opens a collapsed card automatically (nothing stored; the remembered collapse returns when the problem clears); syncing or details loading do not override a remembered collapse; pressing Collapse during an error collapses until the failing set changes or reload | Builder |
| 2026-12-12 | Owner feedback after Phase 1: (1) a started sync must show in the card and the list must reload when a source finishes, without a page refresh; (2) collapsed card lists every platform; (3) hide/show becomes an icon near Sync All and the card moves under it; (4) drop "All sources synced"; (5) the "details paused" message must not show after a finished sync. Item 1 shipped as `fix/library-sync-live-refresh`; the rest follow as separate PRs | Claude |
| 2026-12-12 | Owner feedback items 2 and 4 shipped as `feat/sync-sources-collapsed-chips`: the source chips stay visible when the card is collapsed (collapsing hides only the progress detail), and the "All sources synced" / "No sources synced yet" / "N sources need attention" summary line is removed because it misled when only some accounts are connected | Claude |
| 2026-12-12 | Owner decisions: the toggle hides the whole card (not just collapses); freshness added with outdated limits of 2 days (Steam) and 14 days (Xbox, PlayStation, Switch); toggle shows a dot for attention/outdated; card hidden by default when everything is fresh. Added Phase 1b with three PRs | Claude |
| 2026-12-12 | Phase 1b-1 built on `feat/sync-sources-hide-toggle`: the remembered choice moves to a new key `ng_sources_hidden` (the old `ng_sources_collapsed` meant collapse-to-chips and is ignored); the dot has only the danger level for now, amber arrives with 1b-2; "quiet" (default hidden) means something synced, nothing syncing or failing, details not loading | Claude |
| 2026-12-12 | Phase 1b-2 built on `feat/sync-sources-freshness`: freshness is computed in the browser from `last_sync_at` (limits in `OUTDATED_AFTER_MS`); "Synced" is dropped from synced chips ("Steam: 940 games · 2h ago"); an outdated source is not quiet, so a card with no remembered choice shows; the amber dot yields to red | Claude |
| 2026-12-12 | Phase 1b-3 built on `fix/sync-details-after-platform-sync`: `DETAILS_BLOCKED_AFTER` is 3 hours; a successful Xbox, PlayStation or Switch sync queues the IGDB and HowLongToBeat jobs at once (`kick_details_enrichment`; a queue failure is logged and ignored); the blocked copy reads "Some game details are still waiting. They fill in on their own.". Steam already enriches after its own sync. Phase 1b is complete | Claude |
| 2026-12-12 | Phase 1 and Phase 1b marked done (PRs #295 to #301); Phase 2 not started | Claude |
| 2026-12-20 | Phase 2 built: per-game `details_state` derived without a migration; one-time ready notice that holds the card open until dismissed, then hides a quiet card and moves focus; library cards reserve the genre row and show a placeholder while details load | Claude |
| 2026-12-20 | Phase 2 marked done after checking the code on main (ready notice, per-card placeholders, per-game `details_state`, all with tests); noted that the game detail view has no per-game loading states and is outside this spec | Claude |
| 2026-12-23 | Phase 1 requirement boxes ticked after checking main (Phase 1 shipped in #295 to #301); the collapsible card was replaced by the hide toggle in Phase 1b-1 | Claude |
