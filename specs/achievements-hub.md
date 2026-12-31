# Spec: Trophies & Achievements Hub

> **Status**: `approved`
> **Area**: `full-stack`
> **Last updated**: 2026-12-31

---

## 1. Problem / motivation

NextGame already syncs aggregate trophy and achievement counts across PlayStation, Xbox, and Steam, and stores individual unlock records for Xbox (during sync) and Steam/PlayStation (lazily on demand). However, players have **no dedicated place to browse their trophy and achievement progress across platforms**. Today, achievement progress is buried as a single flat percentage bar inside `GameDetailModal.tsx`, Steam/PlayStation rarity percentages are discarded or never captured, PlayStation tier counts (Platinum/Gold/Silver/Bronze) are summed into points and thrown away, Xbox Gamerscore per achievement and rarity percentages are dropped during parsing, and `/api/stats` computes `avg_rarity_score` by averaging plain completion percentage (`UserGame.achievement_score`) instead of real rarity.

This feature introduces a unified **Trophies & Achievements Hub** at `/achievements` (linked from the main navigation in `frontend/lib/nav.ts`), backed by real rarity, tier, point, and base-vs-DLC set data in Postgres.

---

## 2. Requirements

### Must-have

#### Hub Page (`/achievements`)
- [ ] **Top-level navigation:** Add `/achievements` ("Achievements" with a trophy/award icon) to `NAV_ITEMS` in `frontend/lib/nav.ts`.
- [ ] **3 clickable platform summary cards as the filter:** PlayStation, Xbox, and Steam cards sit at the top and **act as the one-click filter** — there is no separate filter bar above them.
  - All 3 platforms are selected by default.
  - Clicking one card focuses the view on that platform.
  - Clicking the focused card again resets the selection back to all 3 platforms.
  - **PlayStation card:** Trophy Level + **Platinum / Gold / Silver / Bronze** trophy cup counts (rendered with high-craft local emblem assets) + Base/DLC awareness.
  - **Xbox card:** Exact 3-part layout:
    1. **Total Gamerscore** (green `G` medallion + milestone progress bar)
    2. **Total Achievements** (hex trophy badge)
    3. **Mythic Achievements** (emerald 8-point crystal star)
  - **Steam card:** **Base 100%** blue scalloped ribbons + **DLC Sets** purple scalloped ribbons + rare achievement count + sets completed.
- [ ] **Highlight strip (Latest + Rarest):** Directly beneath the 3 summary cards, show **Latest Achievement** and **Rarest Achievement**. Updates dynamically based on the active platform selection.
- [ ] **3-column game card grid on desktop:** Tight, scannable layout with zero wasted horizontal space, using **real `Game.header_image` / `Game.capsule_image` cover art** from Postgres (with graceful fallback when missing), sorted by **latest achievement unlock first** (combined across the selected platforms).
  - **Xbox Mythic frame:** Emerald laurel frame wrapping *outside* the cover art (never clipped by `overflow-hidden`) when all **base game** achievements are earned (0G, retroactive, permanent even if DLC leaves total completion `< 100%`).
  - **PlayStation card metadata:** Visible P/G/S/B trophy counts + DLC badge/count + dual-color base/DLC progress bar.
  - **Steam card metadata:** Visible blue Base ribbons + purple DLC ribbons + dual-color segmented progress bar + rare count.
  - **Nintendo Switch:** Excluded honestly from trophy/achievement counts and the hub grid (zero fake `0%` bars).
- [ ] **Local emblem assets:** High-craft, open-source-safe SVG/PNG emblem assets stored in `frontend/public/icons/achievements/` matching authentic platform silhouettes and color identity. Zero external hotlinks.

#### Backend Data Capture & API
- [ ] **Migration `0084_achievements_hub_data.py`** (`down_revision = "0083"`): Extend `user_game_achievements` with nullable columns:
  - `rarity_pct` (`Float`) — global unlock percentage (`0.0`–`100.0`)
  - `points` (`Integer`) — Xbox Gamerscore / PSN trophy points (`15`/`30`/`90`/`300`)
  - `is_rare` (`Boolean`) — platform-reported or derived rarity flag (e.g. `rarity_pct < 10.0` when platform does not supply one)
  - `is_base_game` (`Boolean`) — whether the achievement belongs to the base game (`True`), a DLC/expansion (`False`), or unknown (`None`)
  - `set_id` (`String`) — stable set/group identifier (e.g. PSN `trophy_group_id`)
  - `set_name` (`String`) — human-readable set/group name (e.g. PSN `trophy_groups_summary()` name)
  - `icon_url` (`String`) — optional achievement/trophy icon URL
- [ ] **Persist platform-level extras** on `UserGameSource.platform_extra` / `PlatformAccount`:
  - **PSN:** tier counts (`bronze`/`silver`/`gold`/`platinum` earned & defined), trophy group names from `trophy_groups_summary()`, and account-level `trophy_level` (stored on `PlatformAccount` or derived summary metadata).
  - **Xbox:** `mythic_unlocked` (`bool`) and `mythic_unlocked_at` (`ISO datetime | None`), derived accurately from base-game completion (or official Xbox field when present).
- [ ] **PSN detail capture:** Capture `trophy_earned_rate` (`rarity_pct`), `trophy_rare` (`is_rare`), trophy points (`TROPHY_POINTS[trophy_type]`), and `trophy_group_id` / `set_id` / `is_base_game` inside `fetch_trophy_detail()` in `backend/services/psn.py`. Persist tier counts in `psn_sync.py`.
- [ ] **Xbox detail capture:** Parse `rarity.currentPercentage` (`rarity_pct`) and per-achievement Gamerscore (`points` via existing `_gamerscore()`) inside `parse_achievement_entries()` in `backend/services/xbox.py`. Already present in the JSON payload — **zero extra API calls**.
- [ ] **Steam rarity capture:** Reuse Steam's public `ISteamUserStats/GetGlobalAchievementPercentagesForApp/v0002/` call alongside `fetch_achievement_detail()` in `backend/api/steam.py` (rate-budgeted via the existing `_steam_get` / `call_policy` lane and cached in-memory).
- [ ] **Fix `/api/stats` `avg_rarity_score`:** Compute average real `UserGameAchievement.rarity_pct` across unlocked achievements with non-null rarity (falling back to `0.0` when none are populated yet) instead of averaging plain completion percentage (`UserGame.achievement_score`).
- [ ] **Hub API endpoint:** Add `GET /api/achievements/hub` (in a new router `backend/api/achievements.py`, mounted at `/api/achievements`) returning:
  - Platform summary stats (PlayStation, Xbox, Steam — always full totals for the 3 cards)
  - Dynamic `latest_achievement` and `rarest_achievement` highlights for the selected platform filter
  - Paginated game rows ordered by latest unlock timestamp descending, with per-platform breakdowns, base/DLC splits, Mythic status, and cover art URLs.

#### Game Detail Modal (Phase 3)
- [ ] Upgrade the single flat Achievements bar in `frontend/components/GameDetailModal.tsx` into a **platform-native 3-card strip** (PlayStation / Xbox / Steam, showing only platforms where the user owns the game with achievements) plus a **collapsible Base-vs-DLC drawer** listing grouped achievements with rarity badges and unlock dates.

### Nice-to-have
- [ ] Lazy on-demand rarity/detail refresh button on a game card inside the hub for Steam/PSN titles without fetched detail yet.
- [ ] Keyboard shortcut / ARIA live region announcing the active platform filter change and updated game count.

### Out of scope
- **Automatic Steam DLC set detection:** Steam's public `GetSchemaForGame/v2` Web API does not expose DLC achievement sets. Schema columns (`set_id`, `set_name`, `is_base_game`) remain ready across all platforms so a future manual or unofficial set-mapping provider can plug in cleanly.
- **Nintendo Switch achievements/trophies:** Switch has no platform achievement system; it is excluded honestly rather than showing `0%` bars.
- ***"Finished · Trophy Hunting"* library status:** Future hook — noted here as a planned follow-up so users can distinguish finished-story games they are actively trophy-hunting from `playing`/`backlog`. Not part of this spec's 3 phases.
- **Full-library retroactive Steam/PSN backfill:** Fetching per-game detail for an entire library at once would blow rate budgets; this spec only enriches on sync (Xbox, PSN tier counts) and lazy/background detail fetches (Steam, PSN individual trophies).
- **Multi-user leaderboards or friend comparisons:** NextGame is single-user only.

---

## 3. Architectural considerations

| Decision | Option A | Option B | Chosen | Reason |
|---|---|---|---|---|
| Migration numbering | Branch from `46a5416dd43a` | Continue sequential head `0083` (`0084_achievements_hub_data.py`) | B | Confirmed `0083_merge_history.py` is the active sequential HEAD (`46a5416dd43a` is an older restored revision off `0010`). |
| Hub API router placement | Add route under `backend/api/library.py` | New dedicated `backend/api/achievements.py` mounted at `/api/achievements` | B | Matches repo convention (`stats`, `wrap_up`, `catalog`, `reviews`, `profile` each own a domain router) and keeps `library.py` focused. |
| PSN tier counts storage | Dedicated columns on `user_game_sources` | `UserGameSource.platform_extra` JSONB | B | Keeps `user_game_sources` platform-neutral per its model docstring; PSN already stores `np_communication_id` in `platform_extra`. |
| Steam rarity fetch | New separate HTTP call | Extend existing `fetch_live_achievement_names()` in `backend/api/steam.py` to cache `{apiname: pct}` | B | `GetGlobalAchievementPercentagesForApp/v0002/` is already called and cached in `steam.py` — returning percentages alongside names costs zero extra requests. |
| Steam DLC achievement sets | Scrape unofficial third-party sites | Keep `set_id`/`set_name`/`is_base_game` nullable in schema; report unknown/base honestly | B | Steam's public `GetSchemaForGame/v2` Web API does not expose DLC set boundaries. Keeping the schema unified lets a future manual or unofficial mapping plug in without a migration. |
| Xbox Mythic unlock | Require `100%` total completion including DLC | Derive from all **base-game** achievements earned (0G, retroactive, permanent even if DLC adds more) | B | Matches owner-validated Mythic rules: DLC additions must never revoke a previously earned Mythic laurel frame. |
| `/api/stats` `avg_rarity_score` | Keep averaging `UserGame.achievement_score` | Average real `UserGameAchievement.rarity_pct` for unlocked rows (default `0.0` when unpopulated) | B | Current behavior silently averages plain completion % despite the field name. Fixed as part of Phase 1 while bumping `_CACHE_KEY_PREFIX`. |
| Platform emblem assets | External CDN hotlinks | Local open-source-safe SVG/PNG assets in `frontend/public/icons/achievements/` | B | Zero external dependency, works offline/self-hosted, consistent color identity and sizing. |
| Xbox Mythic frame clipping | CSS border inside card `overflow-hidden` container | Laurel SVG frame positioned *outside* the cover image wrapper | B | Guarantees the emerald laurel frame is never clipped on any viewport width. |

**Constraints & performance notes:**
- `UserGameAchievement` carries an existing index on `user_game_source_id`; Phase 1 adds an index or relies on `user_game_source_id` + `unlocked_at` for sorting/latest-unlock queries efficiently. (Let's add a lightweight index on `unlocked_at` if needed during implementation, or aggregate per source.)
- **Rate budgets:** Steam calls must continue routing through `_steam_get` with the appropriate `Lane` (`INTERACTIVE` vs `BACKGROUND`). PSN `fetch_trophy_detail` and `trophy_groups_summary` must remain inside `psn_rate_limit` / lazy fetch flow — never run unthrottled across an entire library.
- **SQLite test compatibility:** Migration and model changes use standard SQLAlchemy types and the repo's `json_column()` helper so both Postgres (`JSONB`) and SQLite test suites pass cleanly.
- **Xbox `parse_achievement_entries` safety:** Missing/null `rarity` or non-numeric `currentPercentage` must safely yield `rarity_pct=None` without dropping the achievement row.

---

## 4. Implementation plan

Each phase maps to **one focused PR**. Do not mix phases in a single PR.

### Phase 1 — Backend schema, parsers & migration `0084`

**Goal**: Capture real rarity, points, rarity flags, base/DLC set metadata, PSN tier counts/level, and Xbox Mythic status in Postgres, and fix `/api/stats` `avg_rarity_score`.

**Changes**:
- `backend/alembic/versions/0084_achievements_hub_data.py` — `down_revision = "0083"`; add nullable columns on `user_game_achievements`: `rarity_pct`, `points`, `is_rare`, `is_base_game`, `set_id`, `set_name`, `icon_url` (and optional `ix_user_game_achievements_unlocked_at` index).
- `backend/models.py` — add matching columns to `UserGameAchievement`.
- `backend/services/psn.py` — capture `trophy_earned_rate` (`rarity_pct`), `trophy_rare` (`is_rare`), trophy points via `TROPHY_POINTS`, and `trophy_group_id` -> `set_id` / `is_base_game` (`trophy_group_id == "default"`) in `fetch_trophy_detail()`; preserve `bronze`/`silver`/`gold`/`platinum` tier counts on `PSNTitle`; add helper to read `trophy_level` and `trophy_groups_summary()`.
- `backend/services/psn_sync.py` — persist PSN tier counts (`earned`/`defined` per tier) and trophy group summary names into `UserGameSource.platform_extra`.
- `backend/services/xbox.py` — in `parse_achievement_entries()`, extract `rarity.currentPercentage` (`rarity_pct`), derive `is_rare`, extract Gamerscore via existing `_gamerscore()` (`points`), and extract `icon_url` when present in `mediaAssets`.
- `backend/services/xbox_sync.py` — persist derived `mythic_unlocked` and `mythic_unlocked_at` in `UserGameSource.platform_extra` when all base-game achievements are unlocked.
- `backend/api/steam.py` — extend `fetch_live_achievement_names()` with a percentage-preserving helper (`fetch_global_achievement_percentages()`) so `fetch_achievement_detail()` populates `rarity_pct` and derived `is_rare` with zero extra API calls.
- `backend/services/achievement_detail.py` — persist all new columns (`rarity_pct`, `points`, `is_rare`, `is_base_game`, `set_id`, `set_name`, `icon_url`) in `upsert_achievements()`.
- `backend/api/stats.py` — update `avg_rarity_score` to average real `UserGameAchievement.rarity_pct` across unlocked rows with non-null rarity (bump `_CACHE_KEY_PREFIX` to `stats:v8:`).

**Test plan**:
- Unit: `parse_achievement_entries()` extracts `rarity_pct`, `points`, `is_rare`, and handles missing/malformed `rarity` safely.
- Unit: PSN `fetch_trophy_detail()` & `_apply_trophies()` extract `trophy_earned_rate`, `trophy_rare`, `TROPHY_POINTS`, `is_base_game`, and tier counts.
- Unit: Steam `fetch_achievement_detail()` joins cached percentages into `rarity_pct` without making a duplicate request.
- Unit: `upsert_achievements()` writes and updates all new columns idempotently.
- Integration: Migration `0084` upgrades cleanly from `0083` and downgrades cleanly back to `0083`.
- Integration: `GET /api/stats` returns real average rarity (and `0.0` when no rarity data exists), never plain completion %.
- Gate: `python -m pytest tests/ --cov=. --cov-report=term-missing` stays ≥ 80%.

### Phase 2 — `/achievements` hub API, UI & emblem assets

**Goal**: Ship the unified `/achievements` hub page with sidebar nav, 3 clickable platform summary cards, dynamic Latest/Rarest strip, 3-column game card grid with real cover art and Xbox Mythic laurel frame, and local emblem assets.

**Changes**:
- `backend/api/achievements.py` — new router mounted at `/api/achievements` in `backend/main.py` exposing `GET /api/achievements/hub` (optional query param `platform=all|playstation|xbox|steam`, `page`, `page_size`). Excludes Switch titles without trophy systems.
- `backend/schemas.py` — add Pydantic response schemas (`AchievementsHubResponse`, `PlatformAchievementSummary`, `AchievementHighlight`, `AchievementGameCard`, etc.).
- `frontend/public/icons/achievements/` — add local, open-source-safe SVG/PNG emblem assets:
  - PlayStation: Platinum, Gold, Silver, Bronze trophy cups
  - Xbox: Green `G` Gamerscore medallion, Hex trophy badge, Emerald 8-point crystal star (Mythic), Emerald laurel frame
  - Steam: Blue scalloped ribbon (Base 100%), Purple scalloped ribbon (DLC Sets)
- `frontend/lib/nav.ts` — add `{ href: "/achievements", label: "Achievements", icon: Trophy }` to `NAV_ITEMS` (and update nav doc comment).
- `frontend/lib/api.ts` & `frontend/types/` — add typed `getAchievementsHub()` helper and TypeScript interfaces.
- `frontend/app/achievements/page.tsx` — render the `/achievements` hub page.
- `frontend/components/achievements/` — focused components:
  - `PlatformSummaryCards.tsx` (3 clickable filter cards: PlayStation, Xbox exact 3-part layout, Steam)
  - `AchievementHighlightStrip.tsx` (Latest + Rarest, reacts to active platform filter)
  - `AchievementGameCard.tsx` (3-column grid card with real `header_image`/`capsule_image`, unclipped Xbox Mythic laurel frame, PSN P/G/S/B + dual-color bar, Steam Base/DLC ribbons + dual-color bar)

**Test plan**:
- Backend integration: `GET /api/achievements/hub` returns accurate platform totals, filters highlights & game list by `platform`, orders games by latest unlock descending, handles empty accounts, and excludes Switch.
- Frontend unit: `PlatformSummaryCards` click toggles single-platform focus and second click resets to all 3.
- Frontend unit: `AchievementGameCard` renders unclipped Mythic laurel frame for completed Xbox base games even when DLC brings total `< 100%`, dual-color bars for PSN/Steam, and fallback cover art when images are null.
- Frontend unit: `AchievementHighlightStrip` updates when platform filter changes.
- E2E / A11y: Playwright test navigates to `/achievements`, clicks platform summary cards, verifies keyboard navigation and WCAG 2.1 AA compliance via axe.
- Gate: Frontend `npm run lint`, `npm run test:coverage` ≥ 80%, backend pytest ≥ 80%.

### Phase 3 — `GameDetailModal` platform-native 3-card strip & Base-vs-DLC drawer

**Goal**: Replace the single flat Achievements bar inside `GameDetailModal.tsx` with a platform-native summary strip and a collapsible Base-vs-DLC achievement drawer.

**Changes**:
- `backend/api/library.py` (or `backend/api/achievements.py`) — expose per-game grouped achievement detail (`GET /api/achievements/game/{game_id}`) returning base vs. DLC sets, rarity, points, and unlock timestamps.
- `frontend/lib/api.ts` — add typed `getGameAchievements(gameId)`.
- `frontend/components/GameDetailModal.tsx` — replace lines ~932–947 with the platform-native 3-card strip (PlayStation / Xbox / Steam) and a collapsible Base-vs-DLC drawer with rarity badges.
- `frontend/components/achievements/GameAchievementDrawer.tsx` — grouped list component with base/DLC headers, rarity percentages, and unlock dates.

**Test plan**:
- Backend integration: `GET /api/achievements/game/{game_id}` returns grouped base/DLC sets and returns empty/404 cleanly for Switch or unknown games.
- Frontend unit: `GameDetailModal` renders only the platform cards that apply to the game, expands/collapses the Base-vs-DLC drawer, and shows rarity badges.
- E2E: Open a game modal from `/achievements` and `/library`, verify keyboard accessibility of the collapsible drawer.
- Gate: Frontend `npm run lint`, `npm run test:coverage` ≥ 80%, backend pytest ≥ 80%.

---

## 5. Open questions

All core requirements and architecture decisions are resolved. Minor implementation choices deferred safely to build time:

- [ ] Exact numeric threshold for derived `is_rare` when a platform does not supply a boolean rarity flag (default proposed: `rarity_pct < 10.0`).
- [ ] Whether `trophy_level` is stored on `PlatformAccount` (e.g. a small metadata column) or inside a dedicated summary cache populated during `psn_sync` — confirm during Phase 1 PR review without blocking migration `0084` (nullable JSON or column).
- [ ] Future follow-up (not blocking): design spec for the *"Finished · Trophy Hunting"* library status.

---

## 6. Change log

| Date | Change | Author |
|---|---|---|
| 2026-12-31 | Initial approved spec covering Phase 1 (migration `0084`, parsers, `/api/stats` rarity fix), Phase 2 (`/achievements` hub API/UI/assets), and Phase 3 (`GameDetailModal` 3-card strip & Base-vs-DLC drawer). Confirmed Alembic HEAD `0083`. | spec-writer |
| 2026-12-31 | Phase 3 implemented: added `GET /api/achievements/game/{game_id}`, `GameAchievementDrawer`, and replaced flat Achievements bar in `GameDetailModal` with platform-native 3-card strip & collapsible Base-vs-DLC sets drawer (ready for review). | builder |
