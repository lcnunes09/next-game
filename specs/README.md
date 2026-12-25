# Specs index

This folder holds **feature specs** (problem, requirements, architecture, phases). **`TEMPLATE.md`** is the starting point for new work.

## How specs are split (on purpose)

The recommender domain is large; it is split by **audience and lifecycle**, not duplicated blindly:

| Spec | Role | When to read / update |
|------|------|------------------------|
| **`recommendations.md`** | **Done** — backlog recommendations (owned games, persisted rows, RAG explanations). | Change only if backlog behaviour or API contracts change. |
| **`recommendations-outside-library.md`** | **Done** — Discover (catalog, not owned), wishlist, live API. | Change only if Discover/catalog/wishlist behaviour changes. |
| **`enhanced-recommendations.md`** | **Technical roadmap** — tracking tables, logistic ranker, MMR, strength, phases 0–6. | Change when adding/changing ML pipeline, migrations, or phased delivery. |
| **`recommender-engine-enhancements.md`** | **Product / UX** — trust, labels, taste controls, priorities (“what better means”). | Change for product decisions and gaps vs shipped code (see §1b snapshot). |
| **`explicit-feedback.md`** | Like/dislike, Insights page, feedback in features. | Change when feedback UX or feedback→ranker wiring changes. |
| **`master-game-database.md`** | Master catalog ingestion (IGDB batches, Redis progress, Settings UI). | Change when ingestion or master-db API changes. |
| **`enrichment-rate-limiting.md`** | Cross-process rate limiter (IGDB/HLTB/Steam/SteamSpy) + on-demand enrichment when a game is opened. | Change when adding a new external API call site, or when interactive/background enrichment behavior changes. |
| **`platform-call-safety.md`** | One outbound-call policy for every platform and metadata client: pacing, daily caps, 429/Retry-After, breaker, distinct sync outcomes, usage visibility. | Change when adding a new external service or changing a limit. |
| **`enrichment-retry.md`** | Retry cap, back-off and stored state for failed IGDB/HowLongToBeat lookups; detail view timeout; `next-game data enrichment`. | Change when the enrichment jobs, the on-demand lookup or a game's loading states change. |
| **`chat-knows-you.md`** | Chat answers about a named game or series from structured facts: series entries, ownership, where to get each, honest taste fit, profile card with coverage floors, bounded online lookups. | Change when the chat's game-lookup, profile card or outside-lookup rules change. |

**Rule of thumb**

- **User-visible “what shipped”** for ranking stack: `recommender-engine-enhancements.md` §1b + `enhanced-recommendations.md` phase checkmarks.
- **API routes and file pointers** for backlog vs Discover: `recommendations.md` and `recommendations-outside-library.md`.
- **Avoid** copying the same architecture table into three files; **link** to the canonical spec and add a one-line delta if needed.

## Validation

Specs are occasionally reconciled with the repo (see change logs). If something disagrees with code, **code wins** until the spec is updated.

| Date | Notes |
|------|--------|
| 2026-04-07 | Full pass: added this index; fixed Discover spec (hybrid pipeline); backlog spec (hybrid must-have); enhanced spec (Outcome unshipped, Phase 0B vs `metadata_embedding`, `sync_tasks` not `retrain_tasks`); explicit-feedback → `done`; cross-links. |
