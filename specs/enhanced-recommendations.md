# Spec: Enhanced Game Recommendation System

> **Status**: `evolving` — Phases 0A–4 and 7–9 shipped; Phase 5 in progress (5a outcome tracking, 5b calibration and 5c outcome-weighted retraining done; 5d UI rename open); Phase 6 (model upgrade evaluation) harness built and runnable with `next-game data recs-compare`; not yet run on real data
> **Area**: `full-stack`
> **Last updated**: 2026-12-23

---

## 1. Problem / motivation

The current TF-IDF recommendation system is functional but lacks depth and trustworthiness. It only considers IGDB metadata (genres, themes, game modes) and treats all matches equally. Users have no way to express preferences beyond playtime, recommendations cluster around top-played genres, and there's no feedback mechanism to improve over time. For a system where recommendations are the core differentiator, this is insufficient.

**What historically shipped first**: TF-IDF similarity to most-played games. **As of 2026-Q1+**: hybrid ranking (content + logistic ranker + novelty), MMR diversity, explicit feedback, strength scores, Discover — see phase list below and `recommender-engine-enhancements.md` §1b.

**What should happen**: User provides explicit preferences (questionnaire, reviews, taste description), system learns from their behavior with a personalized ranker, recommendations are diverse and transparent with clear explanations of why they were chosen, and the system improves continuously from feedback.

---

## 2. Requirements

### Must-have
- [x] Event tracking infrastructure (Delivered → Viewed → Interacted)
- [x] **Outcome** events (played within 7 days, finished within 30 days) — `RecommendationOutcome` table, daily measurement task and `/api/recommendations/outcomes/*` endpoints (Phase 5a).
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

**Revision — paginated questionnaire** (evolving, no backend or schema change): the 8 questions rendered as one scrolling step, which made the modal taller than the viewport on phones and buried the Next button. `OnboardingModal` now pages the questionnaire: at most two questions per page, and a multiple-choice question with more than six options (the inferred genre and theme lists) sits on a page alone. Favourites and the taste description follow as the last two steps. Every question on a page must be answered before Next; the submitted payload is unchanged.

**Revision test plan**: unit — the pagination rule (2 per page, long lists alone), per-page validation, progress reflects the page count, Back returns to the previous page.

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

**Status**: `in-progress` — split into small PRs.
- **5a (done 2026-12-23)**: outcome tracking. `RecommendationOutcome` table (migration 0067), pure rules in `recommender/outcomes.py`, `services/outcome_tracking.py`, daily `measure_recommendation_outcomes_task`, `POST /api/recommendations/outcomes/measure`, `GET /api/recommendations/outcomes/stats`. A window still open is unknown (null), never a miss.
- **5b (done 2026-12-23)**: calibration. Strength shown to the user is saved once on `RecommendationDelivered.strength_score` (nullable; rows delivered before migration 0068 have none and are ignored). `recommender/calibration.py` fits a monotonic curve (pool-adjacent-violators, no new dependency) and reports expected calibration error; `POST /api/recommendations/outcomes/calibrate` stores a `ModelPerformance` row once enough measured recommendations exist (default 30).
- **5c (done 2026-12-23)**: outcome-weighted retraining. A recommended game the user then played (within 7 days) or finished (within 30 days) becomes a positive training example even while its total playtime is short (`services/outcome_tracking.positive_outcome_game_ids`, used in `retrain_models`). Misses are never turned into negatives. Rollback safety is the existing eval gate: a candidate model that does not beat the previous accepted one is not saved and the previous model stays on disk (`RankerEvalRun`).
- **5d (open)**: rename "recommendation strength" to "confidence" in the UI. Waits until a calibration fit exists with enough real outcomes and an acceptable calibration error; until then the label stays uncalibrated.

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

**Status**: `in-progress` (2026-12-23) — comparison harness built; not yet run on real data.
- Built: `recommender/ranker_comparison.py` compares the logistic baseline with scikit-learn's histogram gradient boosting (already a dependency, so no XGBoost added) on a seeded holdout, applying the spec's rule: consider an upgrade only if baseline nDCG@10 < 0.60, recommend it only if the candidate improves nDCG@10 by more than 5%.
- Built (2026-12-23): the labeling now lives in `hybrid.build_training_examples`, shared by retraining and the comparison, and `next-game data recs-compare` runs it on the local library read-only and saves a plain-language report outside the repository (`services/recs_compare_cli.py`).
- Open: running `next-game data recs-compare` on the real library and reading the result, and a decision on XGBoost or LightFM only if the harness shows a gap the built-in boosting cannot close.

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

### Phase 7 — Grounded Continue-Playing Nudges

**Status**: `done` (checked against the code on 2026-12-23: completion tiers, `services/nudge_reasons.py`, `reason_chips` and the Round 3 lane weights are on `main`; the individual live-verification notes below were not re-run)

**Goal**: The "Continue Playing" tab's AI-generated nudge had zero grounding — no achievement data, no HLTB data, no game description ever reached its prompt, and its one attempt at personalization (naming the "closest match" library game) had no minimum-similarity gate, producing a confirmed non-sequitur: "You've got over 200 hours in Assassin's Creed Shadows, but Indiana Jones has been sitting idle... maybe it's time to explore that adventure again!" — another game's playtime is never a reason to resume a different one. Separately, the user asked whether real achievement/DLC data could differentiate a genuinely-abandoned game from one that's effectively finished (e.g. sitting at 92% because the last achievements are DLC-gated) — investigation found the raw data exists (every platform sync fetches it) but was discarded after being rolled into aggregate counts, and IGDB's own DLC fields were never queried at all.

**Changes** (4 PRs shipped; a 5th round — arguing the actual "why," below — in progress):
- `backend/models.py` — new `UserGameAchievement` table (per-achievement/trophy name, description, unlock state, keyed off `UserGameSource`); new `Game.igdb_dlc_ids` column; `achievement_score`'s stale "weighted rarity" comment corrected (it's the plain aggregate completion percentage, confirmed live — no rarity data is fetched anywhere in this codebase)
- `backend/services/achievement_detail.py` — new module: Xbox detail persisted during normal sync (already free); Steam needs a new `GetSchemaForGame` call (new `steam_achievements` rate bucket); PSN needs a new, request-doubling per-trophy call (`Client.trophies(..., include_progress=True, trophy_group_id="all")`) — deliberately fetched **lazily, on demand**, only for whatever game a continue-playing explanation is actually asked to explain, not backfilled for the whole library
- `backend/services/completion.py` — new module: real per-game completion signal (achievement % when available, an HLTB-based playtime ratio fallback otherwise), five tiers (`early`/`midway`/`deep`/`edge_of_done`/`complete`), floored (never rounded up to a false "100%")
- `backend/api/igdb.py`, `backend/services/igdb_catalog.py` — `dlcs`/`expansions` added to existing IGDB queries (no new call) — "does this game have DLC", never "does the user own it" or "is a specific achievement DLC-gated" (neither is answerable with any platform API used in this codebase)
- `backend/recommender/hybrid.py` — `get_continue_playing_recommendations` threads the completion signal + `has_dlc` into each result
- `backend/api/recommendations.py` — `get_continue_playing_explanation` gates the "closest match" comparison on `classify_comparison_strength(...) == "strong"` (Phase 4's own axis, reused rather than a new invented threshold) instead of an ungated raw similarity call; feeds the real completion signal into the nudge prompt
- `backend/llm/ollama_client.py` — `generate_continue_playing_nudge` rewritten: a real "their own progress" fact line, a tier-driven tone line (the DLC hedge is explicitly phrased as "might be," never a stated claim), a status line distinguishing a deliberate "paused" from a neglected "playing"; both existing grounding tiers (cross-attribution, numeric-claim) now applied to its output; `known_ratings` renamed to `known_percentages` throughout the module (a real achievement-percentage fact is now something this file states, not just IGDB ratings); `_HOURS_CLAIM_PATTERN` fixed to catch the bare "200h" shorthand the module's own prompts use (shipped as its own tiny PR first, since it changes shared guard behavior)
- `backend/schemas.py` — `ContinuePlayingItemRead` gains `status`, `achievement_unlocked`, `achievement_count`, `completion_percent`, `completion_kind`, `completion_tier`, `hltb_progress_ratio`, `has_dlc`
- Frontend: `ContinuePlayingCard.tsx` surfaces the same Progress/Story-progress/Paused fields the nudge is grounded in (shipped)

**Round 2 — argue the actual "why come back," not just restate the stats** (2026-09-02, in progress): the shipped grounding above killed the non-sequitur and made every stated number real, but the user's own follow-up complaint on 5 real post-fix nudges was that they still never make a case for the game itself — "Does it match my playstyle? is it actually a good game? ... why should I give it a chance comparing to way other games that are out there? was it for me?" Investigation (an Explore + a Plan pass, both live-verified) found every signal needed already exists elsewhere in the codebase (the Discover/Library/Wishlist "Strength" score, real Steam review retrieval already used by the sibling `generate_grounded_explanation`, and the already-computed-but-prompt-restricted "closest match" comparison) — this round is pure threading + prompt design, no new signal computation:
- `backend/llm/ollama_client.py` — `generate_continue_playing_nudge` gains three new optional params (`user_avg_playtime_hours`, `game_reviews`, `taste_description`) and a new `_nudge_quality_line()` helper (IGDB rating when `rating_count >= 10`, review-sentiment banding, HLTB length-fit vs. the player's own average — the exact three inputs `calculate_strength_score` already scores this game on) — all THIS game's own signals, never a comparison game's numbers, preserving the hours-non-sequitur fix. The "Closest match" rule is loosened from "only a taste anchor... never the reason to return" to a real reason to give the game a chance (shared genres/themes only) — the ban on stating that game's hours/rating/any number stays absolute. `game.description` (Story/premise) and real Steam review quotes (`services/rag.retrieve_relevant_reviews`/`format_reviews_for_prompt`, same mechanism `generate_grounded_explanation` already uses) are threaded in too. Tier B's `known_percentages`/`known_hours` extended with the quality line's own real numbers — no new claim-class regex needed.
- `backend/api/recommendations.py` — `get_continue_playing_explanation` threads `user_avg_playtime_hours`/`game_reviews`/`taste_description` into the live endpoint (the same query patterns already used 4x elsewhere in this file) — shipped and live-verified against the account's real library.
- Live verification against the exact 5 games from the user's own complaint (Terraria, Momodora, Shady Part of Me, Super Alloy Ranger, Indiana Jones and the Great Circle) surfaced a further, real gap: even with genuine quality/taste-fit/story material present in the prompt, the model sometimes spent the ENTIRE nudge on the progress figure alone anyway (Terraria, reproduced 3 times in a row) — a prompt-compliance gap, not a missing-data one. Fixed by making the Task line explicit and mandatory: sentence 1 is the progress hook, but at least one later sentence MUST draw on the quality/fit/story material, and a nudge that only restates progress/hours/percent/achievement-count facts is defined as not completing the task. Re-verified live across all 5 games (4 repeated regenerations for Terraria specifically) — every nudge now states a genuine reason beyond raw stats.
- The mandatory-material fix above surfaced a further, real gap once the model was leaning harder on its "argue the why" material: nudging Windbound, it wrote "just like the Roguelike and open world games you love" — neither term was anywhere in Windbound's own Genres/Themes/Player tags actually given to it (both are real Steam tags on the game, but past the top-8 slice the prompt shows; confirmed live). The model borrowed the words straight from the player's own `taste_description` and credited them to the game as if confirmed — a self-attribution fabrication distinct from the cross-game misattribution Tier A already guards, and from Tier B's numeric-claim check. Fixed with a new deterministic guard, `_strip_taste_only_trait_claims` (mirrors `_strip_cross_attributed_sentences`'s design): a small, hardcoded genre/theme vocabulary (IGDB's own controlled taxonomy — confirmed live, 23 genres + 21 themes cover the whole ~10k-game catalog — plus a few Steam-tag-only genre words like "Roguelike"/"metroidvania" that aren't in IGDB's taxonomy at all) is checked for terms present in `taste_description` but NOT in the exact genre/theme/Player-tags slice actually placed in the prompt for this game; a sentence stating one of those unverified terms is dropped whole. Backed by a matching rule bullet (defense in depth, same as every other guarded claim class in this file). Live-verified: replaying the exact reported Windbound sentence through the real pipeline, the guard correctly drops the fabricated sentence and keeps the true one.
- Re-verifying live after both fixes above, a second variant of the achievement-count hallucination (`_ACHIEVEMENT_COUNT_CLAIM_PATTERN`, from the prior round) turned up: Indiana Jones and the Great Circle, real remaining count 10 given, the model wrote "...achievements, leaving just 14 more!" — the word "achievement(s)" was in the sentence, just not immediately adjacent to the fabricated "14" this time ("14 more", not "14 achievements"), so the original adjacent-word-only pattern missed it. Fixed with a second, narrower pattern (`_ACHIEVEMENT_REMAINING_CLAIM_PATTERN`, matching "N more/left/remaining/away/short/to go") checked only when the sentence mentions achievements at all, validated against the same `known_counts`. Live-verified against the exact reported sentence: dropped correctly, true sentence survives.

**Round 3 — rotate the lane, rank by what's worth returning to, and make the nudge state computed reasons** (2026-09-02, in progress). User, verbatim: *"There are 3 main issues with the recommendation system for 'Continue Playing'… 1. it's always recommending the same games; 2. I still see the recommendation being achievement driven; 3. They are not at all reasoned."* Root causes, all confirmed live against the account's 106 playing/paused games:
- (1) `get_continue_playing_recommendations` scored `0.7*taste_fit + 0.3*staleness` where staleness (`1 - exp(-days/60)`, rounded to 3dp) is exactly 1.0 for anything untouched ≥457 days — so the lane was a pure, deterministic TF-IDF sort of a closed pool, with no MMR, no `RecommendationDelivered` rows and therefore no way for `_repeat_delivery_penalties` (the app's existing rotation mechanism) to apply. Same ten games on every visit and every refresh.
- (2a) That ranking never looked at completion tier, favorite flag, the user's own rating or quality: the live top 10 was almost entirely barely-started games (0.1–0.5h) while genuinely in-progress ones (midway/deep/edge-of-done, favorites) ranked below them, and a 45/100 game sat at #6. (2b) The nudge prompt's own Task line and first rule mandated "sentence 1 is their own progress/staleness" — the previous round's deliberate design, now rejected.
- (3) The 7B local model was handed raw facts and asked to "argue why"; it produced filler and parroted `taste_description` adjectives. Contributing gaps: `steam_tags[:8]` is store feature categories for some games (Terraria's first 8: Single-player, Multi-player, PvP, Steam Achievements…), whole-sentence guard drops can orphan the rest with no game name, and `logging.getLogger("llm")` was never raised to INFO so the guard drop-stats line was invisible in production.

Three PRs, in order:
- **(a) Lane ranking + rotation** — `recommender/hybrid.py`: score = `0.35*taste_fit + 0.35*investment + 0.20*quality + 0.10*staleness` (`CONTINUE_PLAYING_WEIGHT_*`), where investment is a completion-tier ladder (edge_of_done 1.0 … early 0.35, unknown 0.2) plus favorite/own-rating bonuses, quality is `quality_prior_score` with the length axis neutral, and staleness is log-scale saturating at two years. Finished games (`tier == "complete"`) are skipped. Barely-started games (<60 min, early/unknown tier) get a reserved minority of slots (`CONTINUE_PLAYING_BARELY_STARTED_SLOTS = 3` of 10; user's own call), in-progress first. MMR (`mmr_rerank`, fixed λ=0.8, theme/tags keys, genre cap) de-clumps each partition. Rotation: new nullable `RecommendationDelivered.context` column (migration `0058`), `_repeat_delivery_penalties(..., context=)` filters the 5-batch window per lane (`None` = the legacy NULL stream the other three lanes keep reading, so they are unchanged), and the endpoint now logs delivered rows with `context="continue_playing"` and returns `delivered_id`. Decision: a context column over a batch-id prefix (unindexed `LIKE`, and the library endpoint compares batch ids exactly). Follow-up caught live the moment rotation shipped: every visit to the tab re-ranked and minted a new batch, so the list changed each time the user left the page and came back — rotation is meant to answer the Refresh button, not navigation. The list is now a per-user cached batch (Redis, 24h TTL, same pattern as the stats cache) regenerated only on `?refresh=1`, which only the Refresh button sends; without Redis every call stays live, as before.
- **(b) Reasoned nudge** — reasons computed deterministically in a new DB-free `services/nudge_reasons.py` (taste match against a strong comparison ranked favorite > finished > rated > most-played, progress only when it's a real reason, questionnaire axis incl. q1 ↔ Steam tags, quality with an honest "Fair warning" for mixed reviews, length fit, one digit-free reviewer quote, premise as last resort); the LLM only phrases the top 3, numbered, with `taste_description` removed from the prompt entirely (kept only for the Tier A2 guard); a deterministic template fallback (`render_nudge_fallback`) when Ollama fails, when the guards strip everything (they hand back the raw text in that case — never shipped now) or when what survives never names the game; `services/game_features.descriptor_tags()` feature-tag exclusion before the `[:8]` slice (also applied to the discover explanation); `llm` logger at INFO. The DB-aware assembly lives in `recommender/nudge_inputs.py` (comparison pool widened 2→5, still gated to "strong", with `UserGame.is_favorite`/`status`/`personal_rating` on each seed — `ComparisonSeed` has no hours field at all). Decision: reasons in Python over prompt-only — three rounds of prompt rules had not stopped filler or parroting, while every number/trait the model may state is now one a reason licensed, so the existing guards verify it exactly.
- **(c) Card** — `ContinuePlayingItemRead.reason_chips`: the list endpoint runs the same `build_reasons_for_user_game` (without review retrieval, which is per-explanation cost) and returns each reason's short label, so `ContinuePlayingCard` shows the WHY before the nudge is expanded and card and nudge can never disagree; `useViewportTracking` on the card against the lane's own `delivered_id`, and opening/regenerating the nudge logs a "click" interaction, so `_repeat_delivery_penalties` can tell a card that was looked at (or engaged with) from one scrolled past unread; a "Barely started" label marks the reserved-slot games.
- **(d) No achievement framing, and a way out** — user, verbatim, on the first Round 3 nudges ("Assassin's Creed Mirage has you 82% of the way through with just 11 achievements left…"): *"the games are focusing in achievement completion, and I don't want that AT ALL. it's about 'why I should come back to finish', or, if I already finished, to put the game as finished."* An achievement percentage says nothing about how much of the GAME is left — a game can be finished at 82%. Achievement-based `progress` reasons and chips are gone entirely (only HLTB story progress — "roughly Xh of the main story to go" — remains, since that IS "come back to finish"); the tone lines carry no counts or percentages; the prompt forbids achievement/trophy/full-clear talk and `_strip_achievement_talk` drops any such sentence deterministically (Tier B already drops the counts, none being licensed any more); the DLC hedge went with it. The card gains "Finished it? Mark as played" (status `played`, locked), which removes it from the lane and invalidates the cached batch (`invalidate_continue_playing_batch`, called from the library status PATCH). The achievement Progress row on the card stays — it was asked for as data, the nudge just no longer argues from it.
- **(e) Two more grounding gaps caught live after (d)**: Hollow Knight (89h played, ~27h main story) got "At ~27h, it's about the length of games you usually finish", which the model rendered as "plenty left to explore" — `_length_reason` now yields nothing once the player has already played ≥75% of the main story's length (`LENGTH_ALREADY_PLAYED_RATIO`). And Stardew Valley (90h) was compared to Prison Architect, a game with one hour on it, as "which you've already played" (paraphrased to "enjoyed") — the seed set (`hybrid.MIN_PLAYTIME_SEED`) is for taste similarity, not for citing a game to the user as evidence; `build_comparison_seeds` now only keeps a strong match that is a favorite, finished, rated ≥7 or has ≥10h on it (`COMPARISON_MIN_PLAYTIME_MINUTES`), and the last-resort relationship phrase is "a game you've put real time into".

**Explicitly out of scope this phase** (real gaps, not silently dropped): per-platform DLC *ownership* detection (Steam's own owned-games sync has no app-type filter at all today — a separate, pre-existing issue); achievement-to-DLC attribution for Steam/Xbox (no API exposes it; PSN's trophy groups are the one partial exception, not built this round); the multi-platform achievement-count double-counting in `library_rollup.recompute()` (worked around locally in `completion.py`'s per-source selection, not fixed at the source); printing a game's IGDB rating-count as a bare number in the nudge (no existing Tier B claim class covers that shape); `generate_grounded_explanation` (the discover/library explanation sibling) also takes `taste_description` and a truncated Player-tags slice and has the identical latent self-attribution risk `_strip_taste_only_trait_claims` was just built for — not fixed there this round, since no live case has been confirmed for that path yet, but the same guard should be reused rather than reinvented if one turns up.

**Test plan**: `tests/unit/services/test_completion.py`, `test_achievement_detail.py` (new); `tests/unit/api/test_steam.py`, `tests/unit/services/test_xbox.py`/`test_xbox_sync.py`, `tests/unit/services/test_psn.py`/`test_psn_sync.py` (per-platform detail fetch/parsing); `tests/unit/llm/test_ollama_client.py` (tier boundaries, tone/status lines, the DLC hedge, both grounding tiers against real vs. fabricated claims); `tests/integration/api/test_recommendations.py` (comparison-strength gating, schema serialization, end-to-end). Live-verified against the real dev account at each step (Terraria's actual achievement schema fetched live; Cities: Skylines' 16 real DLC ids persisted end to end).

**Migration**: Yes — `0056_user_game_achievements.py`, `0057_game_igdb_dlc_ids.py`, `0058_recommendation_delivered_context.py` (Round 3a).

---

### Phase 8 — Discover/New-Releases Response Caching

**Status**: `done` (checked against the code on 2026-12-23: `_discover_redis()` and `invalidate_discover_batches()` exist in `backend/api/recommendations.py` and are called from `backend/api/library.py`; the other call sites listed below were not each re-checked)

**Goal**: Part of a broader app-wide performance pass (backend N+1s, frontend rendering, infra). `get_discover_recommendations`/`get_new_releases_recommendations` are the single most expensive request path in the app — the full hybrid pipeline (candidate query, TF-IDF, a ≤300-candidate scoring loop with per-candidate embedding/quality/learned-ranker inference, MMR rerank, diversity badges) runs synchronously and **uncached on every single GET** (confirmed live: ~10-11s per call against the real dev account). Every sibling recommendation surface already caches: `get_continue_playing` (Redis, 24h TTL, `?refresh=1` bypass, `invalidate_continue_playing_batch` on the library status PATCH — Phase 7 Round 3a, above) and `/api/stats` (`api/stats.py`, same `safe_redis_from_url` pattern). Discover/New-Releases are the two recommendation endpoints that never got this treatment.

This does not weaken `recommender-engine-enhancements.md`'s "no silent long waits" must-have (§2, heavy ranking work must show loading feedback during refresh/recompute): a cache miss still runs the full pipeline behind the frontend's existing loading state, exactly as today; a cache hit just makes the common case fast instead of adding a new wait anywhere.

**Changes**:
- `backend/api/recommendations.py` — new `_discover_redis()`/`_new_releases_redis()` helpers, structurally identical to `_continue_playing_redis()` (`safe_redis_from_url(get_settings().redis_url, decode_responses=True)`, `except Exception: return None`). Cache keys `f"discover:v1:{user.id}:{limit}"` / `f"new_releases:v1:{user.id}:{limit}"` (versioned prefix, matching `_CONTINUE_PLAYING_CACHE_PREFIX`'s own `:v1:` convention). TTL 30 minutes (`_DISCOVER_CACHE_TTL`/`_NEW_RELEASES_CACHE_TTL` = `30 * 60`) — shorter than continue-playing's 24h since the candidate pool itself (not just per-user state) can move via the hourly `embed_game_metadata_task`/catalog ingest tasks, longer than stats' 5 min since neither lane needs near-real-time freshness. Both endpoints read-through on a hit (return the cached, already-serialized `DiscoverItemRead` list — no delivered-row logging, no strength/subscription computation) and, on a miss, run the existing pipeline unchanged and write the result before returning — the same shape `get_continue_playing` already established, no new caching primitive.
- New `invalidate_discover_batches(user_id)` (mirrors `invalidate_continue_playing_batch`, `rc.scan_iter(match=f"discover:v1:{user_id}:*")` + `rc.delete(*keys)`, wrapped in the same `try/except: pass`) — one function invalidating both the discover and new-releases prefixes for a user (a status/favorite/hidden change or a profile update affects candidate filtering for both lanes identically, so one call site, not two). Wired into:
  - `backend/api/library.py` — the game-status/hidden/favorite PATCH (~line 163, the same call site `invalidate_continue_playing_batch` already hooks into for Round 3a).
  - `backend/api/library.py` — `_sync_library_bg`'s full-sync completion, alongside the existing stats-cache `_invalidate` call there, since a sync can change owned-game exclusions the candidate pool depends on. Its Celery duplicate (`tasks/sync_tasks.py`'s `sync_library_task`, the scheduled/nightly path) does not invalidate the stats cache either today — a pre-existing gap, not fixed in this PR, so this stays consistent with that existing precedent rather than fixing it only for the new cache.
  - `backend/api/recommendations.py` — the dismiss/interested feedback endpoints (existing `RecommendationFeedback` write sites), since a dislike/dismiss must be reflected in the very next Discover fetch, not up to 30 minutes later.
  - `backend/api/profile.py` — questionnaire and taste-description update endpoints, since both feed `quality_prior_score`'s questionnaire-match term and the taste embedding used for semantic similarity.
- Both endpoints' docstrings ("Live only — not persisted") get a short addendum noting the response is now cache-backed per-user for up to 30 minutes, not persisted as a `Recommendation` row — the "not persisted" claim about DB storage stays true, only the "always freshly computed" implication changes.
- Falls through to live compute on any Redis error (connection failure, serialization issue) — same defensive `try/except: pass` discipline as every existing cached endpoint in this codebase; a cache-layer failure must never break the endpoint itself.

**Test plan**: `tests/integration/api/test_recommendations.py` — a second call with the same `limit` returns the cached payload without re-invoking `generate_discover_recommendations`/`generate_new_releases_recommendations` (mock + call-count assertion, same pattern as the existing query-count regression tests); a differing `limit` misses the cache; each invalidation trigger (status PATCH, sync completion, dismiss/interested feedback, profile update) actually clears the next call's cache hit; a Redis error during read or write falls through to a normal live response rather than a 500. Live-verified against the real dev account: cold (cache-miss) vs. warm (cache-hit) latency captured in the PR description; every invalidation trigger exercised for real, confirming the *next* Discover/New-Releases request reflects the change rather than serving stale cache.

**Migration**: No.

---

### Phase 9 — Edition/Duplicate-Matching Fixes for New Releases

**Status**: `done` (2026-09-03)

**Goal**: User-reported, live: "Ghost of Yotei: Complete Edition" and "Crimson Desert Enhanced" both surfaced in New Releases despite the player already owning/playing a different edition of each — and the "why" explanation for Ghost of Yotei cited the player's own owned "Ghost of Yōtei" as "games you enjoy such as...", a literal self-reference. Root-caused to three independent gaps in the existing owned-edition matching (`recommender/hybrid.py`), all confirmed against the real dev account's actual catalog rows:

1. `_is_edition_of_an_owned_game`'s separator list (`:`, ` -`, ` (`) doesn't cover a bare space before a plain marketing word — "Crimson Desert **Enhanced**" slipped through.
2. The owned "Ghost of **Yōtei**" (macron) vs. the candidate "Ghost of **Yotei**: Complete Edition" (plain o) — different Unicode characters break a plain `.lower()` prefix match entirely, even though it's the same game.
3. The real dev account owns a game named "Crimson Desert Enhanced", and IGDB separately lists a catalog-side duplicate of the exact same title under a different, unlinked igdb_id (confirmed live: ids 125633 and 414979, no `igdb_version_parent` connecting them). `_is_edition_of_an_owned_game` deliberately skips an exact-name match on the assumption the id-based canonical-id exclusion (`_owned_canonical_igdb_ids`) already owns that case — it doesn't, since the two ids are entirely unlinked. The same gap exists candidate-pool-internally too (`_dedupe_editions`), independent of ownership: two unowned candidates can be the same real release under two different igdb_ids.

**Changes** (`backend/recommender/hybrid.py`):
- New `_normalize_for_name_match(name)` (NFKD-decompose + strip combining marks + lowercase) — used everywhere a game name is compared for identity, replacing plain `.lower()`.
- New `_EDITION_MARKER_PHRASES` (curated: enhanced, remastered, definitive/complete/ultimate/deluxe/goty/anniversary/extended/special/gold/legendary edition, director's cut, redux, reborn, revamped) — checked as a whole-phrase prefix of the suffix after a bare space, deliberately not "any bare space" (would misclassify a genuine sequel like "Doom Eternal" against owned "Doom").
- New `is_exact_owned_duplicate` check in `_passes_candidate_filters` (shared by discover/subscription/new-releases) — excludes a candidate whose exact normalized name matches an owned game's, closing the gap `_is_edition_of_an_owned_game`'s own exact-match skip left open.
- `_dedupe_editions` gains a second pass: exact normalized-name match among already-IGDB-matched candidates (gated to `igdb_id is not None` on both sides — two catalog-unmatched rows sharing a name is far more likely coincidental than the same real release, and this gating was needed to stop the pass from colliding with test fixtures that reuse a default game name).
- New `_is_same_underlying_game(a, b)` (canonical-id match, or the edition-name heuristic checked bidirectionally) — wired into `most_similar_seed_games_blended` so it never returns a seed that is the same underlying release as the candidate, fixing the self-referential explanation at its source (used by every "why you'd like this" explanation path: discover, library, continue-playing).

**Test plan**: `tests/unit/recommender/test_hybrid.py` — new `TestNormalizeForNameMatch`, `TestIsSameUnderlyingGame`, `TestDedupeEditions`; extended `TestIsEditionOfAnOwnedGame` (bare-space marker word, multi-word phrase, word-boundary false-positive guard, diacritic mismatch), `TestOwnedGameNames` (diacritic stripping), `TestMostSimilarSeedGamesBlended` (self-reference excluded; a genuinely different seed still returned), `TestGetNewReleasesCandidateGameIds`/`TestGetDiscoverCandidateGameIds` (both real confirmed-live cases, end to end). `git stash` load-bearing check passed (collection-level `ImportError` without the source change); a targeted second check confirmed the exact-name-duplicate fix specifically (not just the module as a whole) is load-bearing. Full suite green.

**Live-verified** against the real dev account: both "Crimson Desert Enhanced" catalog rows and "Ghost of Yotei: Complete Edition" now excluded from both the New Releases and Discover candidate pools; a fresh `?refresh=1` New Releases batch no longer contains either; `most_similar_seed_games_blended(db, ghost_of_yotei_complete_edition_id, seed_ids)` against the real account's real seed pool (which does contain the owned base game) now returns Assassin's Creed Shadows/Valhalla instead of the self-referential match.

**Migration**: No.

---

## 5. Open questions

- [x] Should questionnaire be raw JSON or normalized columns? **Answered**: Raw JSON for MVP
- [x] Should embeddings be in Phase 0 or deferred? **Answered**: Phase 0B optional, defer if 0A takes longer
- [x] Should onboarding be Phase 1 or Phase 6? **Answered**: Phase 1 (critical for trust)
- [x] Should passive ignore be penalized? **Answered**: No, only active negative feedback
- [ ] What visibility threshold for RecommendationViewed? **Proposed**: 500ms
- [ ] Should we track viewport percentage (50% visible vs. 100%)? **Proposed**: No for MVP, binary visible/not-visible
- [x] How to measure "finished within 30 days"? **Answered (5a)**: `completed_at` (first 100% completion) inside the window, or status set to "played" inside the window

---

## 6. Change log

| Date | Change | Author |
|---|---|---|
| 2026-03-14 | Initial draft based on multi-round feedback and constraint analysis | AI Agent |
| 2026-04-07 | Reevaluation: Phase 4 marked **done** (rec_strength, API enrichment, RecommendationCard/DiscoverCard). Header status clarified. Cross-link: product-facing gaps (match label rename, hidden seeds) live in `recommender-engine-enhancements.md` §1b. | — |
| 2026-04-07 | Validation pass: intro updated; Outcome tracking unshipped; Phase 0B superseded by `metadata_embedding`; `retrain_tasks.py` → `sync_tasks.py`; Phase 5 task path clarified. | — |
| 2026-09-01 | Phase 7 added: grounded continue-playing nudges (real per-achievement/trophy detail, IGDB DLC detection, comparison-strength gating, prompt regrounding) — status header and Last updated bumped; this session's own preceding 5-6 phases of shipped recommender work were never retroactively backfilled into this spec, a known gap, out of scope for this entry. | Claude |
| 2026-09-02 | Phase 7 extended with a "Round 2" entry: the shipped grounding fixed the non-sequitur but nudges still didn't argue why the game itself was worth returning to (user feedback on 5 real post-fix nudges) — new quality/review/taste-fit/story material threaded into `generate_continue_playing_nudge`, the "closest match" rule loosened from anchor-only to a real (still hours-free) reason. | Claude |
| 2026-09-02 | Phase 7 "Round 3" added (three PRs): the lane returned the same games every visit (deterministic TF-IDF sort, saturated staleness, no delivery logging) and ranked barely-started games above genuinely in-progress ones; the nudge was still progress-led and unreasoned. (a) investment-led ranking + per-lane rotation via a new `RecommendationDelivered.context` column (migration `0058`) + MMR + reserved barely-started slots; (b) deterministic reasons layer feeding the LLM; (c) card chips + view tracking. | Claude |
| 2026-09-03 | Phase 8 added: Discover/New-Releases response caching, part of an app-wide performance pass. Mirrors the already-shipped `get_continue_playing` Redis-cache pattern (Phase 7 Round 3a) — 30-minute per-user TTL, invalidated on status/hidden/favorite changes, sync completion, dismiss/interested feedback, and profile updates. Confirmed live: ~10-11s per uncached call today, the single most expensive request path in the app. | Claude |
| 2026-09-03 | Phase 9 added and shipped: user-reported live bugs — an already-owned game's edition (or a plain IGDB catalog duplicate under a different igdb_id) surfacing in New Releases, and a self-referential "why" explanation citing the candidate's own owned base game as a "similar" comparison. Fixed via Unicode-diacritic-aware name normalization, a curated bare-space edition-marker-word list, an exact-name-owned-duplicate exclusion, and a same-underlying-game guard on the shared comparison-seed selector. | Claude |
| 2026-12-16 | Phase 1 revised (evolving): onboarding questionnaire paginated (≤2 questions per page, long multiple-choice lists alone) after a design review found the single-step modal overflowed the viewport. No API, schema or payload change. | Claude |
| 2026-12-23 | Phase 5a shipped: outcome tracking (played within 7 days, finished within 30 days) with a daily measurement task and stats endpoints. Header and open question on "finished" updated. | Claude |
| 2026-12-23 | Phase 5b shipped: strength saved at delivery, calibration curve and error stored in `model_performance`, calibrate endpoint. Retraining and UI rename split out as 5c. | Claude |
| 2026-12-23 | Phase 5c shipped: outcome-weighted retraining (positive signal only; existing eval gate is the rollback safety). UI rename split out as 5d, waiting on real calibration data. | Claude |
| 2026-12-23 | Phase 6 harness added: offline logistic vs boosted-tree comparison with the spec's gate and 5% rule, using scikit-learn (no new dependency). Not yet run on real data. | Claude |
