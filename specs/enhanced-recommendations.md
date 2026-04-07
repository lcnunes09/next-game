# Spec: Enhanced Game Recommendation System

> **Status**: `in-progress` — Phases 0A–3 and **Phase 4 (backend + API + cards)** shipped; Phase 5+ open.
> **Area**: `full-stack`
> **Last updated**: 2026-04-07

---

## 1. Problem / motivation

The current TF-IDF recommendation system is functional but lacks depth and trustworthiness. It only considers IGDB metadata (genres, themes, game modes) and treats all matches equally. Users have no way to express preferences beyond playtime, recommendations cluster around top-played genres, and there's no feedback mechanism to improve over time. For a system where recommendations are the core differentiator, this is insufficient.

**What historically shipped first**: TF-IDF similarity to most-played games. **As of 2026-Q1+**: hybrid ranking (content + logistic ranker + novelty), MMR diversity, explicit feedback, strength scores, Discover — see phase list below and `recommender-engine-enhancements.md` §1b.

**What should happen**: User provides explicit preferences (questionnaire, reviews, taste description), system learns from their behavior with a personalized ranker, recommendations are diverse and transparent with clear explanations of why they were chosen, and the system improves continuously from feedback.

---

## 2. Requirements

### Must-have
- [x] Event tracking infrastructure (Delivered → Viewed → Interacted)
- [ ] **Outcome** events (played within N days, etc.) — **not implemented**; no `RecommendationOutcome` table (Phase 5).
- [x] Rich game feature store (Steam tags, popularity, sentiment; **semantic metadata embeddings** on `Game` via `metadata_embedding` / `game_embeddings.py` — not the separate “Phase 0B feature_embedding columns” draft; those were not added)
- [x] User preference collection (8-question questionnaire, game reviews, taste description)
- [x] Basic onboarding flow (questionnaire + pick 5 games + optional taste description)
- [x] Learned ranker baseline (logistic regression over user behavior + item features)
- [x] Versioned ranking config (weights as config, not architecture)
- [x] MMR diversity reranking (prevent clustering, surface hidden gems)
- [x] Recommendation strength scoring (uncalibrated, transparent factor breakdown)
- [x] Temporal split validation (train on old, validate on new)

### Nice-to-have
- [ ] Outcome tracking and calibration (played within 7 days, finished within 30 days)
- [ ] Feedback loop with weekly retraining
- [ ] Model upgrade evaluation (XGBoost if baseline underperforms)
- [ ] Advanced cold-start ranking refinement

### Out of scope
- True collaborative filtering (need multiple users)
- Time-of-day patterns (noise without dense session data)
- Art style / pacing preferences (catalog metadata not rich enough)
- Social features (out of scope for single-user)
- Launch tracking (outcomes are sufficient)
- LLM-based ranking decisions (LLMs for explanation only)

---

## 3. Architectural considerations

| Decision | Option A | Option B | Chosen | Reason |
|---|---|---|---|---|
| Event model | Single "impression" table | Separate Delivered/Viewed/Interacted/Outcome | B | "Returned by API" ≠ "seen by user". Separation prevents CTR pollution |
| Model progression | Start with LightFM | Start with logistic regression | B | Simplest, most interpretable, fastest to debug for one-user system |
| Diversity algorithm | ISOG (O(n log n)) | MMR (simpler) | B | MMR easier to debug, explain, tune; sufficient for v1 |
| Confidence scoring | Hand-written formula as "confidence" | "Recommendation strength" until calibrated | B | True confidence requires calibration against real outcomes |
| Ranking weights | Hard-coded (40/50/10) | Versioned config in DB | B | Weights will be tuned based on offline evaluation |
| Onboarding timing | Phase 6 (nice-to-have) | Phase 1 (must-have) | B | New users need good results immediately to build trust |
| Questionnaire storage | Normalized columns | Raw JSON only | B | Keeps schema simple and flexible for MVP iteration |
| Embedding storage | LargeBinary only | LargeBinary + versioning metadata | B | Re-embedding later is messy without model/version/source tracking |
| Feedback weighting | Passive ignore = -10 | Passive ignore = 0 | B | Users ignore for many reasons ≠ dislike; only penalize active negative |
| LLM role | Ranking decisions | Explanation only | B | LLMs should not be hidden classifiers in ranking loop; keep ranking deterministic |

**Constraints:**
- Single-user system: no collaborative filtering, just personalized learned ranking over that user's own behavior
- Local deployment: no production SLA pressure, can iterate fast
- Cost-conscious: start minimal (logistic regression), expand only when proven necessary
- Trust-first: transparency and calibration more important than fancy ML

---

## 4. Implementation plan

### Phase 0A — Minimal Tracking + Essential Game Features

**Goal**: Build minimal viable event logging (Delivered/Viewed/Interacted) and enhance game feature store with tags, popularity, sentiment.

**Changes**:
- `backend/models.py` — add `RecommendationDelivered`, `RecommendationViewed`, `RecommendationInteracted` tables
- `backend/models.py` — enhance `Game` table with `steam_tags`, `popularity_score`, `review_sentiment_score`
- `backend/api/recommendations.py` — log Delivered events on GET, add POST /interaction endpoint
- `backend/services/game_features.py` — new service for feature enrichment
- `frontend/lib/tracking.ts` — new utility for logging Viewed and Interacted events

**Test plan**:
- Unit: event table constraints, feature extraction logic
- Integration: Delivered logged on recommendation fetch, Viewed/Interacted endpoints work
- E2E: verify events logged when scrolling recommendations page

**Migration**: Yes — add 3 tracking tables + 3 Game columns

---

### Phase 0B — Embeddings (Optional)

**Status**: **Not implemented as written.** Semantic coverage uses **`metadata_embedding`**, **`metadata_embedding_version`**, **`metadata_embedded_at`** on `Game` (see migration `0024_*`, `services/game_embeddings.py`) for diversity badges and similarity — different column names than this phase originally proposed.

**Goal** *(historical)*: Add versioned embeddings to Game table.

**If revisiting**: Align naming with existing `metadata_embedding*` columns rather than adding parallel `feature_embedding*` columns without a migration plan.

---

### Phase 1 — Preferences + Basic Onboarding ✅

**Status**: `done` (2026-03-14)

**Goal**: Capture explicit preferences (questionnaire, reviews, taste description) and provide basic onboarding for new users.

**Changes**:
- `backend/models.py` — add `UserReview`, `UserProfile`, `UserGameFeedback` tables
- `backend/schemas.py` — add `UserReviewCreate`, `UserReviewRead`, `UserProfileRead`, `UserProfileUpdate`, `QuestionnaireResponse`
- `backend/api/reviews.py` — new router with review CRUD endpoints
- `backend/api/profile.py` — new router with profile CRUD, questionnaire submission
- `backend/services/questionnaire.py` — 8-question taste questionnaire with Pydantic v2 validation
- `frontend/components/OnboardingModal.tsx` — new component with 3-step flow
- `frontend/components/ReviewForm.tsx` — new component for game reviews
- `frontend/app/settings/page.tsx` — add Taste Profile section
- `frontend/app/recommendations/page.tsx` — integrate onboarding modal (auto-triggers on first visit)
- `frontend/app/game/[id]/page.tsx` — add review form to game detail page
- `frontend/lib/api.ts` — add review and profile API functions

**Test plan**:
- Unit: review/profile CRUD, questionnaire validation (8 questions) ✅
- Integration: API endpoint contracts, DB constraints (unique review per user+game) ✅
- Frontend: OnboardingModal, ReviewForm, API client functions ✅
- E2E: complete onboarding flow, submit review, update taste description (manual testing)

**Migration**: Yes — migration 0012 adds 3 new tables ✅

**Commits**: 
- `796b5fc` — backend (models, schemas, API, tests)
- `4cbc32e` — frontend (components, integration, tests)

---

### Phase 2 — Logistic Regression Baseline Ranker

**Status**: `done` (2026-03-14)

**Goal**: Train simplest learned ranker over user behavior + item features. Prove the loop works before adding complexity.

**Changes**:
- `backend/recommender/logistic_ranker.py` — new module with logistic regression implementation ✅
- `backend/recommender/features.py` — new module for feature engineering (user-game similarity, questionnaire match, etc.) ✅
- `backend/recommender/hybrid.py` — update to use versioned RankingWeights config ✅
- `backend/models.py` — add `RankingConfig` table with `is_active`, `created_at`, `created_by`, `notes` ✅
- `backend/recommender/validation.py` — new module for temporal split validation, metrics (nDCG@10, MRR, diversity) ✅
- `backend/tasks/sync_tasks.py` — `retrain_models_task` calls `recommender.hybrid.retrain_models` (TF-IDF + ALS train/save in hybrid; logistic training path lives in offline/validation flows as applicable). There is **no** `tasks/retrain_tasks.py` in the repo.

**Test plan**:
- Unit: feature engineering, implicit score calculation, logistic regression training ✅
- Integration: ranker training task, recommendation generation with hybrid scores (deferred)
- Validation: temporal split (train on old, validate on new) — measure nDCG@10, MRR, intra-list diversity ✅

**Migration**: Yes — migration 0013 adds RankingConfig table ✅

**Commits**:
- `90d581d` — Phase 2 implementation (features, logistic ranker, validation, RankingConfig)

---

### Phase 3 — MMR Diversity Reranking

**Status**: `done` (2026-03-15)

**Goal**: Prevent recommendation clustering and surface hidden gems using MMR algorithm.

**Changes**:
- `backend/recommender/diversity.py` — new module with MMR implementation ✅
- `backend/recommender/hybrid.py` — integrate MMR reranking after ensemble scoring ✅
- `backend/models.py` — add `exploration_preference` (float 0-1) to UserProfile ✅
- `frontend/app/settings/page.tsx` — add exploration slider (0-100%, maps to λ parameter) ✅
- `frontend/components/RecommendationCard.tsx` — add diversity badge (Familiar / New territory / Hidden gem) ✅
- `frontend/components/DiscoverCard.tsx` — add diversity badge ✅

**Test plan**:
- Unit: MMR algorithm correctness, λ parameter mapping ✅
- Integration: diversity reranking pipeline ✅
- Validation: measure intra-list diversity (avg pairwise dissimilarity), genre coverage (# unique genres in top 20) ✅

**Migration**: Yes — migration 0015 adds exploration_preference to UserProfile ✅

**Commits**:
- `1c23895` — MMR diversity reranking module with comprehensive tests
- `3b167c4` — Integrate MMR reranking into hybrid recommendation pipeline
- `cd18fe7` — Add exploration preference slider for diversity control
- `4f1fcd2` — Add diversity badges (Familiar/New territory/Hidden gem) to recommendation cards

---

### Phase 4 — Recommendation Strength + Transparency

**Status**: `done` (2026-04-07) — backend + API + UI; calibration still Phase 5.

**Goal**: Show users why a game was recommended with transparent factor breakdown. Call it "recommendation strength" (uncalibrated) until Phase 5.

**Changes** (as implemented):
- `backend/recommender/rec_strength.py` — strength calculation with boost/penalty factors ✅
- `backend/schemas.py` — `strength_score`, `strength_factors` on `RecommendationRead` / discover reads ✅
- `backend/api/recommendations.py` — `calculate_strength_score` for **library** `GET /{steam_id}` and **Discover** `GET /{steam_id}/discover` ✅ (questionnaire/sentiment TODOs remain in API)
- `frontend/components/RecommendationCard.tsx` — **Strength** row with `InfoTooltip`, factor list, uncalibrated notice ✅
- `frontend/components/DiscoverCard.tsx` — parallel strength UX for Discover ✅
- *Original plan named `StrengthTooltip.tsx`* — implemented **inline** in cards instead of a separate file.

**Test plan**:
- Unit: `tests/unit/recommender/test_rec_strength.py` ✅
- Integration: strength fields on recommendation responses ✅
- E2E: optional; cards render strength when API provides scores

**Migration**: No

---

### Phase 5 — Outcomes + Calibration + Feedback Loop

**Goal**: Add outcome tracking, calibrate strength scores against real outcomes, implement continuous retraining.

**Changes**:
- `backend/models.py` — add `RecommendationOutcome` table, `ModelPerformance` table
- `backend/recommender/calibration.py` — new module for calibration curve fitting
- `backend/tasks/sync_tasks.py` (or dedicated task module) — enhance with outcome-based feedback weighting, calibration, rollback safety
- `backend/api/recommendations.py` — add outcome measurement endpoint
- `frontend/components/RecommendationCard.tsx` — rename "recommendation strength" → "confidence" after calibration

**Test plan**:
- Unit: feedback weighting (active vs. passive separation), calibration curve fitting
- Integration: retraining task with temporal split, rollback safety
- Validation: calibration error decreases, metrics improve after retraining

**Migration**: Yes — add RecommendationOutcome, ModelPerformance tables

---

### Phase 6 — Model Upgrade Evaluation (If Needed)

**Goal**: Evaluate XGBoost or LightFM upgrade if logistic baseline underperforms on offline metrics.

**Changes**:
- `backend/recommender/xgboost_ranker.py` — new module (only if nDCG@10 < 0.60 or diversity < 0.50)
- `backend/recommender/lightfm_ranker.py` — new module (only if XGBoost doesn't help)
- Update hybrid.py to support multiple ranker backends

**Test plan**:
- Validation: compare XGBoost vs. logistic on holdout, measure improvement
- Decision: deploy only if material improvement (>5% nDCG@10)

**Migration**: No

---

## 5. Open questions

- [x] Should questionnaire be raw JSON or normalized columns? **Answered**: Raw JSON for MVP
- [x] Should embeddings be in Phase 0 or deferred? **Answered**: Phase 0B optional, defer if 0A takes longer
- [x] Should onboarding be Phase 1 or Phase 6? **Answered**: Phase 1 (critical for trust)
- [x] Should passive ignore be penalized? **Answered**: No, only active negative feedback
- [ ] What visibility threshold for RecommendationViewed? **Proposed**: 500ms
- [ ] Should we track viewport percentage (50% visible vs. 100%)? **Proposed**: No for MVP, binary visible/not-visible
- [ ] How to measure "finished within 30 days"? **Proposed**: achievement_score = 100% OR status changed to "played"

---

## 6. Change log

| Date | Change | Author |
|---|---|---|
| 2026-03-14 | Initial draft based on multi-round feedback and constraint analysis | AI Agent |
| 2026-04-07 | Reevaluation: Phase 4 marked **done** (rec_strength, API enrichment, RecommendationCard/DiscoverCard). Header status clarified. Cross-link: product-facing gaps (match label rename, hidden seeds) live in `recommender-engine-enhancements.md` §1b. | — |
| 2026-04-07 | Validation pass: intro updated; Outcome tracking unshipped; Phase 0B superseded by `metadata_embedding`; `retrain_tasks.py` → `sync_tasks.py`; Phase 5 task path clarified. | — |
