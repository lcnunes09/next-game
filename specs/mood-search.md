# Spec: Mood Search

> **Status**: `done` — Phases 1–3 shipped; per-user rate limiting remains a nice-to-have
> **Area**: `full-stack`
> **Last updated**: 2026-12-20

---

## 1. Problem / motivation

Mood Search (the "describe what you want to play" box on Recommendations)
was a single freeform LLM call with no candidate list and no grounding.
Confirmed live: asking for "something cozy and relaxing after a long day"
recommended Hades II — one of the account's own 90+ hour favorites — back
as a fresh discovery, and a nonsense query ("asdkjaslkdjaslkdj") still
returned three confident picks with invented justifications. Root cause:
the prompt's own instructions told the model to invent a purchase
suggestion when fewer than 3 backlog games matched, directly contradicting
the shared `SYSTEM_PROMPT`'s "ONLY mention games in the provided profile"
rule, with zero exclusion filtering (a dismissed/disliked/wishlisted game
could be suggested) and zero connection to the catalog at all for
non-backlog suggestions.

This spec turns Mood Search into grounded retrieval + constrained
selection — the shape every other recommendation lane in this app already
uses — so a played, dismissed, disliked, or wishlisted game is
structurally unreachable as a result, not merely unlikely.

---

## 2. Requirements

### Must-have
- [x] Never reference a played, dismissed, disliked, or wishlisted game.
- [x] Structured response (real game ids, names, cover fields) instead of
      free-text prose.
- [x] An honest empty-result state (no candidates, or no confident match)
      instead of a fabricated-looking answer.
- [x] Rate-limited and length-capped, like every other external-facing
      route.

### Nice-to-have
- [ ] Per-user rate limiting (today's limit is a single shared bucket
      protecting the local Ollama process, not a per-user quota).

### Out of scope
- Non-Steam login support for the frontend session itself — dropping the
  backend's dead `current_steam_id` dependency (PR1) is correct on its own
  terms, but the frontend's session model is Steam-only today and is a
  separate, larger change.
- Live-tuning `_TOP_K_PER_POOL`/temperature — shipped with the reasoned
  defaults in PR2, tune later against real usage if needed.

---

## 3. Architectural considerations

| Decision | Freeform generation (before) | Grounded retrieval (chosen) | Reason |
|---|---|---|---|
| Candidate source | None — model invents from training data | Real `Game` rows from the user's backlog + `get_discover_candidate_game_ids` | Reuses the exact exclusion pipeline every other lane already has |
| What the model sees | Full game names, free to paraphrase | Opaque tags (`B1`, `C1`) only | A tag either matches exactly or the pick is dropped — no fuzzy name matching needed |
| Ranking | Static top-30-by-rating, mood-blind | Cosine similarity between the query embedding and each candidate's `metadata_embedding` | Same embedding space real recommendation scoring already uses (`services/embeddings.py`, `services/game_embeddings.py`) |
| Response shape | Raw prose string | `MoodSearchRead` (real game ids + reasons) | Lets the frontend render real, clickable, wishlist-able cards |

Performance: each pool is pre-filtered to `SCORING_POOL_SIZE` (300, the
same constant `_generate_ranked_recommendations` already embeds
synchronously on every Discover/Library load) by `igdb_rating` *before*
anything gets embedded — no new perf envelope beyond what those lanes
already pay.

---

## 4. Implementation plan

### Phase 1 — Hygiene (PR1, shipped independently)
Dropped the dead `current_steam_id` dependency on `/chat` and `/mood`;
added a shared `"ollama"` rate-limit bucket; capped `ChatMessage.message`
at 500 chars; logged `mood_search`'s failure path instead of swallowing it.

### Phase 2 — Grounded retrieval (PR2, backend)
New `recommender.hybrid.get_mood_search_backlog_candidate_ids`; reused
`get_discover_candidate_game_ids` unchanged for the catalog pool; new
`services/mood_search.py` (embed the query, rank both pools by cosine
similarity, tag the top candidates, call the LLM with only those tags,
validate its response against the exact tags it was given); rewrote
`llm.ollama_client.mood_search` to take tagged candidate lists instead of
a raw player profile, with a deterministic tag-validation backstop
(`_parse_and_validate_mood_picks`); new `MoodMatchRead`/`MoodSearchRead`
schemas; `/api/llm/mood` now returns structured matches.

### Phase 3 — Frontend cards (PR3)
Real `MoodResultCard`s (cover, name, reason, backlog badge, wishlist
action) replacing the old `SimpleMarkdown` prose block; separate error vs.
honest-empty-result states.

---

## 5. Open questions

- [ ] Should `_TOP_K_PER_POOL`/temperature be tuned after real usage data
      comes in?
- [ ] Does non-Steam login support ever become a real requirement (see
      Out of scope)?

---

## 6. Change log

| Date | Change | Author |
|---|---|---|
| 2026-09-05 | Initial draft, Phase 1 shipped | Claude Fable 5.1 |
