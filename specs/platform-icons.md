# Spec: Platform icons

> **Status**: `done` — logo markers shipped on library, recommendation and continue-playing cards, filter tabs and the detail view (#311)
> **Area**: `frontend`
> **Last updated**: 2026-12-20

---

## 1. Problem / motivation

Where a game is owned is shown as a text pill ("Steam", "Xbox", "PS5", "Switch") on the cover of library cards and beside the title on recommendation and continue-playing cards. Text pills read as clutter next to the genre and availability chips, vary in width, and are slower to scan than the logos players already know.

---

## 2. Requirements

### Must-have
- [ ] An owned-platform marker is the platform's logo, not its name, on `GameCard`, `RecommendationCard` and `ContinuePlayingCard`.
- [ ] PlayStation consoles share the PlayStation mark and carry a short console suffix (5, 4, 3, 2, 1, Vita, PC) so a PS4 copy is still distinguishable from a PS5 copy.
- [ ] Every marker keeps an accessible name and a tooltip: "In your Steam library".
- [ ] Platform filter tabs on the library show the logo before the label; the label stays because a tab is a control, not a decoration.
- [ ] The brand colour recipes in `lib/platforms.ts` keep tinting the marker.

### Nice-to-have
- [ ] Logos inside `GameDetailModal`'s source list.

### Out of scope
- Subscription badges (Game Pass, PS Plus, ...) stay text: they are a different config and have no shared glyph set.
- IGDB "Available on" chips: they list release platforms, not ownership, and have no per-platform config.

---

## 3. Architectural considerations

| Decision | Option A | Option B | Chosen | Reason |
|---|---|---|---|---|
| Glyph source | `simple-icons` | `@mdi/js` | B | `simple-icons` 16 no longer ships Xbox or Nintendo; `@mdi/js` has Steam, Xbox, PlayStation and Switch in one style, exports plain path strings, and tree-shakes |
| Glyph in config | per-component SVG | `icon` path + `suffix` on `PlatformConfig` | B | One source of truth next to the colours; call sites render `PlatformGlyph` |
| Replace `short` | keep as visible text | drop it | Drop | The only remaining readers were the three badge sites |

Brand marks belong to their owners; they are used here only to identify the platform a game is owned on, in a single-user personal app.

---

## 4. Implementation plan

### Phase 1 — Icons on cards and filter tabs

**Goal**: replace the text pills with platform logos.

**Changes**:
- `frontend/package.json` — add `@mdi/js`.
- `frontend/lib/platforms.ts` — `icon` and optional `suffix` on every `PlatformConfig`; drop `short`.
- `frontend/components/PlatformGlyph.tsx` — the logo plus suffix.
- `GameCard`, `RecommendationCard`, `ContinuePlayingCard` — render `PlatformGlyph` in the existing badge shells.
- `FilterBar` / `SegmentedControl` — optional leading icon on an item.

**Test plan**:
- Unit: every config entry has a path; `PlatformGlyph` names the platform and renders the suffix only for PlayStation consoles; each card shows the glyph and no longer shows the short name; the filter tab renders icon and label.
- Visual: screenshot of `/library` and `/recommendations` at 375 and 1440.

---

## 5. Open questions

- None.

---

## 6. Change log

| Date | Change |
|---|---|
| 2026-12-17 | Spec created and approved by the owner's request; Phase 1 in progress. |
