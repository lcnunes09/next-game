# Spec: Smarter recommendations (backlog & Discover)

> **Status**: `evolving` — reconciled with shipped code 2026-04-07; open gaps below.
> **Area**: `full-stack` (Settings + recommendations UX; backend ranking)
> **Last updated**: 2026-04-07

---

## 1. Problem / motivation

**Today:** NextGame suggests what to play from your **backlog** and what to look at in **Discover** using your play history and game metadata. Each suggestion can include a **short AI explanation** grounded in real reviews (“why this fits you”).

**The gap:** The **order** of suggestions does not always feel as personal or as trustworthy as the **explanations**. The percent match can be hard to interpret. Discover can feel same-y (many similar games in a row). We have not yet decided **how far** to push “smarter ranking” versus keeping the system simple and fast.

**Goal of this spec:** Agree on **what “better” means** for the product (player experience and trust), then ship improvements in **small steps** with a clear first milestone. Technical choices follow from those answers.

**Related:** `specs/README.md` (how recommender specs fit together), `specs/recommendations.md` (library backlog), `specs/recommendations-outside-library.md` (Discover), `specs/enhanced-recommendations.md` (learned ranker, MMR, strength).

---

## 1b. Current implementation snapshot (2026-04-07)

Use this as the source of truth for **what is already shipped** relative to this spec.

| Area | Shipped behaviour | Spec gap (if any) |
|------|-------------------|---------------------|
| **Ranking** | Hybrid **content + learned (logistic ranker when `models/logistic_ranker_v1.pkl` exists) + novelty**, weights from `RankingConfig` (`recommender/hybrid.py`). TF-IDF / IGDB fallback unchanged when content model missing. | ALS still not blended into list scores (see `recommendations.md`). |
| **Variety vs similarity** | **`UserProfile.exploration_preference`** (0–1) persisted; **Settings → Taste Profile** slider; drives **MMR** (`mmr_rerank`) after hybrid scoring for **library** and **Discover**. | Matches §5 “similar vs variety” — **done**. |
| **Diversity badges** | **Familiar / New territory / Hidden gem** via semantic + genre/playtime/theme factors (`diversity.py`); **independent** of MMR λ (copy in Settings explains this). | Aligns with nice-to-have. |
| **Match label** | UI still says **“Match”** / **“Match Score”** with explanatory tooltip (`RecommendationCard`). | §5 wanted **rename** — **not done**; still “honest” copy but same label. |
| **Strength** | **`strength_score` + factor breakdown** on backlog + Discover API responses (`rec_strength.py`, `RecommendationCard`). Uncalibrated; copy notes future calibration. | Trust/clarity — **partially** addressed. |
| **Hidden games** | **Candidates:** unplayed backlog query requires `hidden == false`. **Seeds:** `get_seed_game_ids()` does **not** filter `hidden` — a hidden but played game can still influence taste. | §2 / §5 “never influence taste” — **gap on seeds**. |
| **Recency vs time spent** | Implicit taste uses **playtime-weighted** genre/theme signals in `build_user_profile_dict` / `calculate_implicit_score`; **no** separate Settings sliders for recency vs hours. | §2 “user-configurable levers” — **not done** (only exploration slider exists). |

---

## 2. Requirements

### Must-have

- [ ] **Trust:** Changes either improve clarity (what the score means) or perceived relevance—not only a number users cannot interpret. *(**Partial:** strength row + tooltips; match label still “Match %”.)*
- [x] **No surprises:** Library recommendations still come only from games you own but haven’t played (plus existing rules for paused/abandoned). Discover stays computed when you open it; wishlist behaviour stays as today unless explicitly changed here.
- [ ] **One clear first release:** Ship **one** prioritized improvement (see §4) before stacking more. *(Superseded in practice by incremental delivery; §1b tracks actual ship state.)*
- [ ] **Taste controls in Settings:** How much **time spent** vs **recency** shapes recommendations must be **user-configurable** (not a single fixed formula). Defaults can be sensible; advanced users adjust. *(**Not done** — exploration/variety only.)*
- [ ] **Hidden games:** Games the user has **hidden** must **not** influence inferred taste (seeds / profile). *(**Gap:** seeds can include hidden played games — fix in `get_seed_game_ids`.)*
- [ ] **Heavy ranking work:** If a ranking step becomes noticeably slower, the UI must show **loading feedback** during refresh or recompute (no silent long waits). *(Verify per surface; refresh flows exist for recommendations.)*

### Nice-to-have (approved direction — implement in order after MVP)

- [x] **Richer “what kind of game is this”:** Use more of the metadata we already store so matches aren’t only “same genre tag.” *(Game embeddings, tags, sentiment, MMR, logistic features.)*
- [ ] **Honest match label:** Rename or redefine the label so it doesn’t read like a guarantee (see §7). *(Tooltip improved; **label text** still “Match”.)*
- [x] **Discover variety:** Avoid a long list of near-clones; prefer a spread when the user chooses variety over pure similarity (see §7). *(MMR + exploration preference.)*
- [x] **Smarter list ordering (advanced):** Use richer text/metadata comparison, not only tags—**acceptable** even if refresh is heavier, as long as loading feedback is clear. *(Semantic diversity badges + embeddings path.)*
- [ ] **Steam-only Discover:** **Not** requested. Surfacing non-Steam catalog titles with IGDB links remains acceptable.

### Out of scope (unless this spec is revised)

- Training a **custom** foundation model on your data (distinct from prompts and retrieval we already use).
- Multi-user **“people like you”** recommendations.
- Security/login architecture changes **only** for recommendations.

---

## 3. What to build first (MVP)

**Chosen first milestone:** **(a) Better taste weighting** — including **user-configurable** levers for how much playtime and recency matter, and **excluding hidden games** from taste.

Follow-on work (same spec, later PRs): clearer **match label** + copy, **Discover variety** driven by a **similarity vs variety** preference, richer metadata signal, **advanced** ordering if still valuable after MVP.

---

## 4. How to prioritize what’s next (no matrix)

Use this **ordering** instead of a multi-column table. Fill in the blanks when you revisit priorities after MVP:

1. **First:** *Already set — taste weighting + settings + hidden games.*
2. **Second:** _________________________
3. **Third:** _________________________

**If two goals conflict, which wins?** (One sentence — e.g. “Trust in labels beats squeezing 5% more relevance.”)

*_______________________________________________________________*

---

## 5. Decisions recorded (owner input)

These are the answers captured from product review; they drive implementation.

| Topic | Decision |
|---|---|
| **Match label** | **Rename** (not keep “% match” without a new name). Final label + tooltip copy to be drafted when implementing. |
| **Discover & non-Steam** | **Acceptable** for some games to only have an IGDB link; **no** Steam-only Discover requirement for now. |
| **Similar vs variety** | User should control whether lists lean **more similar** or **more variety**. **Shipped (2026-04-07):** **Settings → Taste Profile → “Variety in lists”** (`exploration_preference` 0–100%) persists to **`UserProfile.exploration_preference`** and sets **MMR λ** in `recommender/hybrid.py` for **library** and **Discover** lists. Independent of per-card **diversity badges** (semantic), as documented in UI copy. |
| **Recency vs time spent** | **Configurable** via Settings (see §2); see also the taste note above. |
| **Hidden games** | **Never** influence taste inference. |
| **Heavier ranking** | **Allowed**; **must** provide loading feedback for long operations. |
| **Ranking vs AI explanation** | **Independent** is OK: both should feel **reasonable** and **personal**; they do **not** need to tell the same story. |

---

## 6. Implementation plan

Phases stay **one milestone per PR** (repo convention).

### Phase 1 — MVP: Taste weighting, hidden games, settings

**User-visible outcome:** Settings controls for how recommendations weigh **time in game** vs **recent play**; hidden games removed from taste signals; lists may shift without a misleading “%” label yet (label polish can follow in Phase 2 if split).

**Product intent:** Recommendations feel **more like your choices**, not an opaque default.

### Phase 2 — Label + copy + variety control

**User-visible outcome:** New **match** label and tooltip; **similarity vs variety** preference **persisted** and applied to ranking.

**Product intent:** **Trust** and **Discover** boredom addressed without changing MVP scope.

### Phase 3 — Richer game signal & optional advanced ordering

**User-visible outcome:** Better use of metadata; optional heavier ranking with **loading** always visible.

**Product intent:** Incremental quality after MVP is validated.

---

## 7. Engineering notes (non-normative)

*For builders; product decisions live in §2–5.*

- **Ranking stack:** `recommender/hybrid.py` — TF-IDF content scores (or IGDB fallback), optional **logistic ranker** (`models/logistic_ranker_v1.pkl`), **novelty** term, then **MMR** with `exploration_preference`. Discover uses the same pipeline with catalog candidates. **ALS** is trained in some deployments but **not** fused into persisted `Recommendation.score` the way content/learned are — see `recommendations.md`.
- **Explanations:** RAG + Ollama are **not** the ranker; §5 independence still holds.
- **Hidden games:** **Candidates** respect `UserGame.hidden`; **seeds** do not yet — add `.filter(UserGame.hidden.is_(False))` (or equivalent) to seed queries in `get_seed_game_ids()` to close §2/§5.
- **Recency vs playtime:** No dedicated Settings fields; implicit scoring lives in `recommender/features.py` (`calculate_implicit_score` and profile builders). A future PR would add user-visible weights without duplicating semantics silently.

---

## 8. Change log

| Date | Change |
|---|---|
| 2026-04-07 | Initial draft (developer-heavy). |
| 2026-04-07 | Rewritten for product readability. |
| 2026-04-07 | Owner notes integrated: configurable taste, rename match label, Discover/IGDB OK, variety vs similarity control, hidden games, loading, independent ranking vs AI, MVP = (a); §3 replaced with simple priority stack; §5 decision table; codebase note on missing variety setting. Status → `review`. |
| 2026-04-07 | **Reevaluation:** Status → `evolving`. Added §1b implementation snapshot (MMR/exploration shipped, strength shipped, match label rename not shipped, hidden-seed gap, no recency/playtime Settings). Updated §2 checkboxes, §5 similar/variety row, §7 engineering notes. |
| 2026-04-07 | Linked `specs/README.md` for spec-folder structure. |
