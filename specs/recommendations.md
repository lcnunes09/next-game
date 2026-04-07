# Spec: Backlog Recommendations

> **Status**: `done`
> **Area**: `full-stack`
> **Last updated**: 2026-04-07

---

## 1. Problem / motivation

A user with hundreds of Steam games has no signal for what to play next from their own backlog. External recommendation engines suggest games to *buy*, not games already *owned*. This feature surfaces the best unplayed games from the user's own library, ranked by how closely they match their demonstrated taste (playtime + ratings), and explains each pick with a personalized, AI-generated rationale grounded in real player reviews.

---

## 2. Requirements

### Must-have
- [x] Recommend games exclusively from the user's own unplayed backlog (no external catalog)
- [x] Rank candidates by similarity to the user's most-played games (content-based, TF-IDF)
- [x] Display match score as a percentage with a plain-language tooltip
- [x] Show HLTB (Story / Extra / 100%) times on each recommendation card
- [x] Provide an AI-generated "Why you'd like this" explanation per game
- [x] Allow the user to regenerate the AI explanation for any individual game
- [x] Graceful fallback to IGDB rating when the content model is not yet trained

### Nice-to-have
- [x] RAG-grounded explanations: retrieve semantically relevant Steam reviews to inject into the LLM prompt rather than relying on model knowledge alone

### Out of scope (this spec)
- **Games outside the user's library** — handled by a separate feature; see `specs/recommendations-outside-library.md` (Discover).
- Purchase flows or store checkout integration.
- **Using ALS scores in the ranked list** — `recommender/als_model.py` may be trained during `retrain_models()`, but backlog ranking uses **content similarity only** (`recommend_content()`); `als_score` on persisted rows is currently **0.0**. A future enhancement may fuse or replace this; see `specs/recommender-engine-enhancements.md` (in `review`).

**Related specs**
- `specs/recommendations-outside-library.md` — Discover (catalog games not owned), wishlist, live discover API.

---

## 3. Architectural considerations

| Decision | Option A | Option B | Chosen | Reason |
|---|---|---|---|---|
| Recommendation scope | Own backlog only | External catalog | A | Surfacing owned games is more actionable and privacy-friendly |
| Similarity signal | TF-IDF on IGDB metadata | ALS collaborative filtering | A (TF-IDF) | Primary ranker is TF-IDF cosine similarity vs a mean taste vector from seeds. ALS is trained in some deployments but **not** blended into `score` today (see out of scope above). |
| AI grounding | Base model knowledge | RAG from Steam reviews | RAG | Base model already knows games; RAG adds personalisation via taste-matched real player quotes |
| Explanation trigger | Pre-generated at refresh | On-demand per card | Hybrid | Explanation is cached in `recommendations.explanation_text`; `?refresh=1` forces regeneration |
| Enrichment timing | Blocking on sync | Background task | Background | Keeps sync fast; IGDB/HLTB enrichment runs as a FastAPI `BackgroundTask` |

**Constraints:**
- Content model is serialised to `backend/models/` (Docker volume `model_data`). First run has no model file — the IGDB-rating fallback handles this transparently.
- Embeddings for RAG are stored as raw `float32` BYTEA in `game_reviews.embedding`. Cosine similarity is computed in Python, not in the DB.

---

## 4. Implementation plan

### Phase 1 — Content model + seed/candidate selection

**Goal**: Generate ranked recommendations from the backlog using TF-IDF cosine similarity.

**Changes**:
- `backend/recommender/content_model.py` — TF-IDF vectoriser, `recommend_content()`
- `backend/recommender/hybrid.py` — seed/candidate selection, `generate_recommendations()`, `save_recommendations()`
- `backend/api/recommendations.py` — `GET /{steam_id}`, `POST /{steam_id}/refresh`, `GET /{steam_id}/refresh-status`
- `backend/schemas.py` — `RecommendationRead`
- `frontend/lib/api.ts` — `getRecommendations()`, `refreshRecommendations()`, `getRefreshStatus()`
- `frontend/app/recommendations/page.tsx` — recommendation grid

**Test plan**:
- Unit: `tests/unit/recommender/test_content_model.py`, `test_hybrid.py` — seed selection, candidate filtering, scoring
- Integration: `tests/integration/api/test_recommendations.py` — endpoint contracts

### Phase 2 — AI explanations (base, no RAG)

**Goal**: Generate a "Why you'd like this" explanation per game using Ollama with player profile context.

**Changes**:
- `backend/llm/ollama_client.py` — `generate_explanation()` prompt template
- `backend/api/recommendations.py` — `GET /{steam_id}/{appid}/explanation`
- `frontend/lib/api.ts` — `getExplanation()`
- `frontend/components/RecommendationCard.tsx` — "Why you'd like this" expandable panel + regenerate button

**Test plan**:
- Unit: mock `ollama.Client.chat`; assert prompt contains player profile fields
- Integration: test explanation caching (second call returns stored text without hitting Ollama)

### Phase 3 — RAG-grounded explanations

**Goal**: Retrieve taste-matched Steam reviews and inject them into the explanation prompt.

**Changes**:
- `backend/services/embeddings.py` — `embed_text()`, `bytes_to_vec()`, `cosine_sim()`
- `backend/services/rag.py` — `_build_taste_query()`, `retrieve_relevant_reviews()`, `format_reviews_for_prompt()`
- `backend/llm/ollama_client.py` — accept `game_reviews` param and inject review block into prompt
- `backend/api/recommendations.py` — pass retrieved reviews to `generate_explanation()`

**Test plan**:
- Unit: `tests/unit/services/test_rag.py` — taste query construction, review retrieval with/without embeddings, fallback to vote-sort
- Unit: `tests/unit/services/test_embeddings.py` — encode/decode roundtrip, cosine similarity correctness

---

## 5. Open questions

- [ ] Should the match score tooltip be shown on mobile (currently hidden below `sm:` breakpoint)?
- [ ] Should paused/abandoned games that are also taste seeds appear in recommendations as candidates at all? Currently excluded from candidates if they are seeds — revisit if users want them re-surfaced.

---

## 6. Change log

| Date | Change |
|---|---|
| 2026-03-12 | Retroactively documented from implemented feature |
| 2026-04-07 | Aligned with codebase: removed stale “no external discovery” out-of-scope; cross-linked Discover spec; documented that ALS is not used in backlog ranking; linked draft enhancements spec. |
