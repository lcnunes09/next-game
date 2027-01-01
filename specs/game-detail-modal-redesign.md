# Spec: Game Detail Modal Redesign

> **Status**: `done`
> **Area**: `frontend`
> **Last updated**: 2027-01-01

---

## 1. Problem / motivation

Today, `GameDetailModal` mixes personal ownership/progress controls with third-party catalog metadata (IGDB & HowLongToBeat) in one long, narrow (`max-w-2xl`) vertical scroll. Key pain points:

- The **hero banner** (`h-60`) pushes status, rating, and actions far down the modal.
- **Playtime** sits in a 5-box stat grid alongside 4 catalog boxes (Main Story / Co-Op, Main + Extra, Completionist, IGDB), creating an orphan `IGDB` box on the second row at `sm:grid-cols-4`.
- **Metadata** (`Available On`, `Themes`, `Game Modes`, `Perspectives`) renders as four stacked uppercase pill walls that bloat scroll depth.
- **Maintenance actions** (`Merge duplicate`, `Reset to auto`, `Hide` / `Unhide`, `Wrong match?`) are scattered across ownership pills, the status header, the rating row, and external links.
- A duplicate `sr-only` `DialogDescription` is rendered inside both `DialogContent` and `DialogHeader`.

The redesign widens the modal, trims the hero, cleanly separates **Your Game** (always visible above tabs for owned games) from **IGDB & HLTB catalog data**, introduces **3 clear tabs** (`My Progress | About | Review`), and gathers maintenance actions into a quiet, **always-visible `Manage:` row** (no hidden `•••` menu).

---

## 2. Requirements

### Must-have

- **Modal frame & hero**
  - Widen the dialog from `max-w-2xl` to `max-w-3xl`.
  - Trim hero banner height from `h-60` to `h-44 sm:h-48`.
  - Remove the duplicate `sr-only` `DialogDescription` (keep the single Radix `DialogDescription` directly inside `DialogContent`).
- **Clear separation of *Your Game* vs. catalog data (owned games: `inLibrary`)**
  - Header shows title, a compact genre / year / developer line (plus existing Steam tags when present), and the **Owned copies** strip (`Steam · Digital`, `+ Add copy`, multi-source breakdown tooltip, generic PlayStation console fix, and `playing here` toggle).
  - Always-visible **Your Game** action bar above the tabs:
    - **Row 1**: Your **Playtime** (e.g. `121h 12m played`), **Status** pills (`Playing | Played | Backlog | Paused | Abandoned`), and `fieldsSaveState` (`Saving…` / `Saved` / `Failed to save`, `aria-live="polite"`).
    - **Row 2**: **10-star Rating**, **★ Favorite**, **◎ Trophy Hunt** — plus a slim **`Hunt goal: Base Game | Full 100%`** sub-row shown only when Trophy Hunt is ON.
  - Keep existing auto-save debounce (`500ms`), unmount/game-switch flush, and `auto_pause_skipped_no_date` warning behavior unchanged.
- **Balanced 4-up catalog strip & compact metadata grid**
  - Group third-party stats under an explicit **IGDB & HLTB** label.
  - Render a balanced **4-up strip**: `Main Story` (or `Co-Op` when appropriate) · `Main + Extra` · `Completionist` · `IGDB` (`XX/100`), eliminating the orphan 5th box.
  - Keep contextual inline notices directly under the catalog strip (`detailsNotice` with `Try again`, `hltbNoTimes` with `Recheck` + `Paste a link instead`, `igdbNoRating` with `Recheck match`).
  - Trim very long synopses cleanly with an optional `Show more` / `Show less` toggle.
  - Replace the four stacked uppercase pill walls with a compact **2-column Metadata Grid**: `Developer`, `Year`, `Available On` (capped at ~6–8 items with a `+N more` toggle while preserving the `Exclusive` badge), `Themes`, `Game Modes`, `Perspectives`.
  - Keep external links (`View on Steam`, `View on IGDB`).
- **3 Tabs for owned library games (`inLibrary`)**
  - Use **Radix Tabs** (`role="tablist"` / `role="tab"` / `role="tabpanel"`, keyboard `ArrowLeft` / `ArrowRight` navigation).
  - **`My Progress`** *(default tab)*:
    - Label shows progress count when available (e.g. `My Progress (357/501)`).
    - Contains `GameAchievementDrawer` (3-card platform-native strip + collapsible Base-vs-DLC drawer / flat list).
    - Contains conditional safety/repair banners: `Undo merge` (`reversibleMerges`) and `Split / Unlink duplicate platform IDs`.
    - Contains a quiet, **always-visible `Manage:` row** at the bottom (no hidden `•••` menu): `Merge duplicate` (when eligible), `Reset to auto` (when `statusLocked`), `Hide` / `Unhide`, and `Wrong match?` (opens inline IGDB URL input).
  - **`About`** *(clearly labeled catalog data — "IGDB & HLTB")*:
    - Contains the balanced 4-up catalog strip, inline notices, synopsis, 2-column Metadata Grid, and external links.
  - **`Review`**:
    - Dedicated `ReviewForm` with breathing room.
    - Shows a subtle dot indicator on the `Review` tab when a review exists for the game.
- **Unowned / discover games (`!inLibrary`)**
  - Skip the **Your Game** action bar and skip the 3 Tabs.
  - Render the clean catalog view directly (hero, header, ownership prompt/strip when `isLibraryGame`, 4-up IGDB & HLTB strip, notices, synopsis, 2-column Metadata Grid, external links).
- **Accessibility**
  - Radix `Tabs` semantics with keyboard arrow navigation and visible `focus-visible` rings.
  - Proper `aria-label`s on star rating buttons, icon-only buttons, tab indicators, and inline URL inputs.
  - Color contrast `>= 4.5:1` for text and interactive labels.
  - Safe under `prefers-reduced-motion`.
- **Zero backend / migration changes**
  - 100% frontend refactor reusing every existing API helper and state hook.

### Nice-to-have

- Subtle transition when switching tabs (disabled when `prefers-reduced-motion: reduce`).
- Remember no cross-game tab state unexpectedly: reset back to `My Progress` when opening a different game.

### Out of scope

- Any backend API, schema, or Alembic migration changes.
- Redesigning the internals of `GameAchievementDrawer`, `ReviewForm`, or `MergeGameDialog` beyond optional minimal callback/prop wiring for the `Review` tab dot indicator.
- Introducing a hidden `•••` / overflow dropdown menu for maintenance actions (explicitly rejected by owner).
- Changing how enrichment, auto-save, merge, unlink, or ownership APIs work.

---

## 3. Architectural considerations

| Decision | Option A | Option B | Chosen | Reason |
|---|---|---|---|---|
| **Rollout strategy** | Single large PR | 2 phases (layout/frame first, then Tabs + `Manage:`) | **B** | Keeps diffs reviewable and lets Phase 1 ship with minimal test churn before introducing tabpanel visibility changes in Phase 2. |
| **Tab primitive** | Add `@radix-ui/react-tabs` + thin `components/ui/tabs.tsx` wrapper | Custom local tab state without Radix | **A** | Matches the repo's Radix UI architecture and owner's locked decision; guarantees WAI-ARIA `tablist`/`tabpanel` semantics and roving keyboard focus. *Requires owner sign-off to install `@radix-ui/react-tabs` before Phase 2.* |
| **Maintenance actions** | Hidden `•••` dropdown menu | Always-visible quiet `Manage:` row at bottom of `My Progress` | **B** | Owner explicitly rejected hidden menus; keeps rare actions discoverable without competing with the primary **Your Game** bar. |
| **Review tab dot indicator** | Duplicate `getReviewForGame` fetch in `GameDetailModal` | Lift/notify `hasReview` via optional callback on `ReviewForm` (plus lightweight fetch only if the `Review` tab is unmounted on initial load) | **B** | Avoids redundant network calls once `ReviewForm` has loaded; keeps `ReviewForm` backwards-compatible for any other caller. |
| **Unowned / discover view** | Show disabled `My Progress` & `Review` tabs | Skip Action Bar and Tabs entirely | **B** | Eliminates dead controls when a game is not in the user's library. |

### Constraints & considerations

- **Dependency gate (Phase 2 only)**: `@radix-ui/react-tabs` is **not** currently in `frontend/package.json`. Owner sign-off is required before adding this dependency in Phase 2.
- **Radix `TabsContent` mounting**: By default, Radix unmounts inactive tab panels. Either keep `ReviewForm` flush-safe (it already flushes unsaved edits on unmount) or force-mount only if needed for state preservation; the `My Progress` tab mounts by default so `GameAchievementDrawer` renders immediately.
- **Component decomposition**: `GameDetailModal.tsx` is ~1,724 lines. Extracting small, focused internal sub-sections or colocated helper components inside the modal file (or dedicated files if helpful) is encouraged during implementation as long as behavior and exports remain identical.
- **Test coverage**: Must remain at or above the 80% frontend coverage gate after each phase.

---

## 4. Implementation plan

Each phase is one focused PR. Never mix Phase 1 and Phase 2 in the same PR.

### Phase 1 — Wider modal, trimmed hero, above-the-fold *Your Game* bar, 4-up catalog strip & compact metadata grid

**Goal**: Deliver the visual hierarchy improvements, *Your Game* vs. *IGDB & HLTB* separation, balanced 4-up stat strip, and compact 2-column metadata grid while keeping a single vertical scroll.

**Changes**:
- `frontend/components/GameDetailModal.tsx`:
  - Widen `DialogContent` from `max-w-2xl` to `max-w-3xl` and update hero `CoverImage` `sizes` accordingly.
  - Trim hero banner height from `h-60` to `h-44 sm:h-48`.
  - Remove the duplicate `sr-only` `DialogDescription` inside `DialogHeader` (keep the one directly inside `DialogContent`).
  - Refine header to show title + compact genre / year / developer line (plus existing tags when present) and keep the **Owned copies** strip visible above the fold.
  - Move the **Your Game** action bar above the content area for `inLibrary` games:
    - Row 1: Playtime (`formatPlaytime`), Status pills, `fieldsSaveState` (`aria-live="polite"`).
    - Row 2: 10-star Rating, Favorite, Trophy Hunt (+ conditional slim `Hunt goal: Base Game | Full 100%` sub-row).
  - Keep `Reset to auto`, `Hide` / `Unhide`, `Merge duplicate`, and `Wrong match?` functional during Phase 1 (they move into the dedicated `Manage:` row in Phase 2).
  - Label the catalog stats block as **IGDB & HLTB** and make it a balanced **4-up grid** (`Main Story` or `Co-Op` · `Main + Extra` · `Completionist` · `IGDB`), with inline notices (`detailsNotice`, `hltbNoTimes`, `igdbNoRating`) directly underneath.
  - Add clean synopsis truncation with `Show more` / `Show less` toggle for long descriptions.
  - Replace the four stacked uppercase pill walls with a compact **2-column Metadata Grid** (`Developer`, `Year`, `Available On` capped ~6–8 items with `+N more` toggle keeping the `Exclusive` badge, `Themes`, `Game Modes`, `Perspectives`).
- `frontend/tests/unit/components/GameDetailModal.test.tsx`:
  - Update any layout/duplicate-description assertions affected by the refactor.
  - Add focused tests covering the 4-up catalog strip (no orphan Playtime box), **Your Game** bar layout for owned vs. unowned games, synopsis `Show more` / `Show less`, and `Available On` `+N more` toggle while preserving `Exclusive`.

**Test plan**:
- Unit: `cd frontend && npm run lint && npm test` (specifically `GameDetailModal.test.tsx`).
- Coverage: `cd frontend && npm run test:coverage` (>= 80% gate).
- E2E / A11y: `cd frontend && npm run test:e2e` and `npm run test:a11y` (no regressions on dialog accessibility).

---

### Phase 2 — 3 Tabs (`My Progress | About | Review`) + quiet always-visible `Manage:` row

**Goal**: Organize owned library game details into three accessible Radix tabs (`My Progress | About | Review`) and consolidate maintenance actions into an always-visible `Manage:` row at the bottom of `My Progress`.

**Prerequisite**: Owner sign-off to add `@radix-ui/react-tabs` to `frontend/package.json`.

**Changes**:
- `frontend/package.json` (and lockfile): add `@radix-ui/react-tabs`.
- `frontend/components/ui/tabs.tsx`: thin Radix `Tabs` wrapper matching existing `components/ui/*` styling, `focus-visible` rings, and `prefers-reduced-motion` safety.
- `frontend/components/ReviewForm.tsx`: optional `onHasReviewChange?: (hasReview: boolean) => void` prop so `GameDetailModal` can display a subtle dot indicator when a review exists without redundant requests.
- `frontend/components/GameDetailModal.tsx`:
  - For `inLibrary` games, wrap lower sections in Radix `Tabs` defaulting to `my-progress` (resetting to `my-progress` when switching games):
    - **`My Progress`** tab (showing `(unlocked/total)` count when available): `GameAchievementDrawer`, conditional `Undo merge` / `Split / Unlink duplicate platform IDs` banners, and quiet always-visible **`Manage:`** row (`Merge duplicate`, `Reset to auto` when `statusLocked`, `Hide` / `Unhide`, `Wrong match?` opening inline IGDB URL input).
    - **`About`** tab (clearly labeled `IGDB & HLTB`): 4-up catalog strip, inline notices, synopsis, 2-column Metadata Grid, external links (`View on Steam`, `View on IGDB`).
    - **`Review`** tab (with subtle dot indicator when a review exists): `ReviewForm`.
  - For `!inLibrary` games, render the `About` catalog content directly with no Action Bar and no Tabs.
- `frontend/tests/unit/components/GameDetailModal.test.tsx`:
  - Add tests verifying default `My Progress` tab, count label formatting, keyboard `ArrowLeft`/`ArrowRight` switching across tabs, `Review` dot indicator, always-visible `Manage:` row actions (no hidden menu), conditional `Undo merge` / `Unlink` inside `My Progress`, and tabless view for unowned/discover games.

**Test plan**:
- Unit: `cd frontend && npm run lint && npm test`.
- Coverage: `cd frontend && npm run test:coverage` (>= 80% gate).
- E2E / A11y: `cd frontend && npm run test:e2e` and `npm run test:a11y` (verify `role="tablist"`, `role="tab"`, `role="tabpanel"`, keyboard navigation, contrast, and reduced motion).

---

## 5. Open questions

- [x] **Phase 2 dependency sign-off**: Confirm approval to install `@radix-ui/react-tabs` in `frontend/package.json` before Phase 2 begins. *(Approved and installed in Phase 2.)*
- [ ] **Synopsis truncation threshold**: Confirm whether truncating descriptions longer than ~4 lines (CSS `line-clamp-4` with character-length check for showing `Show more`) feels right, or if a fixed character threshold is preferred.
- [ ] **`Review` tab dot indicator on initial open**: Confirm whether fetching `getReviewForGame(game.id)` once when opening an owned game's modal is acceptable to show the dot indicator immediately before the user clicks the `Review` tab.

---

## 6. Change log

| Date | Change | Author |
|---|---|---|
| 2027-01-01 | Initial approved spec covering 2-phase redesign of `GameDetailModal` (wider frame, *Your Game* bar, 4-up IGDB & HLTB strip, 2-col metadata grid, 3 Radix tabs, always-visible `Manage:` row) | Spec writer |
| 2027-01-01 | Phase 2 implemented: installed `@radix-ui/react-tabs` (owner-approved), added `components/ui/tabs.tsx`, added `onHasReviewChange` on `ReviewForm`, added `My Progress` / `About` / `Review` tabs and always-visible `Manage:` row in `GameDetailModal`, folded in Phase 1 a11y/layout polish items, and updated/added unit tests | Builder |
