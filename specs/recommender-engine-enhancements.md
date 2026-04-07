# Spec: Smarter recommendations (backlog & Discover)

> **Status**: `review`
> **Area**: `full-stack` (Settings + recommendations UX; backend ranking)
> **Last updated**: 2026-04-07

---

## 1. Problem / motivation

**Today:** NextGame suggests what to play from your **backlog** and what to look at in **Discover** using your play history and game metadata. Each suggestion can include a **short AI explanation** grounded in real reviews (“why this fits you”).

**The gap:** The **order** of suggestions does not always feel as personal or as trustworthy as the **explanations**. The percent match can be hard to interpret. Discover can feel same-y (many similar games in a row). We have not yet decided **how far** to push “smarter ranking” versus keeping the system simple and fast.

**Goal of this spec:** Agree on **what “better” means** for the product (player experience and trust), then ship improvements in **small steps** with a clear first milestone. Technical choices follow from those answers.

**Related:** `specs/recommendations.md` (library backlog), `specs/recommendations-outside-library.md` (Discover).

---

## 2. Requirements

### Must-have

- [ ] **Trust:** Changes either improve clarity (what the score means) or perceived relevance—not only a number users cannot interpret.
- [ ] **No surprises:** Library recommendations still come only from games you own but haven’t played (plus existing rules for paused/abandoned). Discover stays computed when you open it; wishlist behaviour stays as today unless explicitly changed here.
- [ ] **One clear first release:** Ship **one** prioritized improvement (see §4) before stacking more.
- [ ] **Taste controls in Settings:** How much **time spent** vs **recency** shapes recommendations must be **user-configurable** (not a single fixed formula). Defaults can be sensible; advanced users adjust.
- [ ] **Hidden games:** Games the user has **hidden** must **not** influence inferred taste (seeds / profile).
- [ ] **Heavy ranking work:** If a ranking step becomes noticeably slower, the UI must show **loading feedback** during refresh or recompute (no silent long waits).

### Nice-to-have (approved direction — implement in order after MVP)

- [x] **Richer “what kind of game is this”:** Use more of the metadata we already store so matches aren’t only “same genre tag.”
- [x] **Honest match label:** Rename or redefine the label so it doesn’t read like a guarantee (see §7).
- [x] **Discover variety:** Avoid a long list of near-clones; prefer a spread when the user chooses variety over pure similarity (see §7).
- [x] **Smarter list ordering (advanced):** Use richer text/metadata comparison, not only tags—**acceptable** even if refresh is heavier, as long as loading feedback is clear.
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
| **Similar vs variety** | User should control whether lists lean **more similar** or **more variety**. **Inventory (2026-04-07):** there is **no** existing Settings control in the app for this yet; implementation should **add** a control (e.g. under Settings → Recommendations or adjacent) and **wire it** into the ranking path for backlog and/or Discover as agreed in Phase 2+. |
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

- Today, backlog and Discover **ranking** use **metadata similarity**; **AI explanations** use retrieved reviews and are **not** the ranker. Product choice: ranking and explanation stay **independent** but both **reasonable** (§5).
- Implementing **hidden games** exclusion may touch `UserGame.hidden` and seed selection in `recommender/hybrid.py` — confirm in code during implementation.
- **Similarity vs variety:** not present in codebase at review time; new persistence (e.g. localStorage or `users` table) needs a small design note in the implementation PR.

---

## 8. Change log

| Date | Change |
|---|---|
| 2026-04-07 | Initial draft (developer-heavy). |
| 2026-04-07 | Rewritten for product readability. |
| 2026-04-07 | Owner notes integrated: configurable taste, rename match label, Discover/IGDB OK, variety vs similarity control, hidden games, loading, independent ranking vs AI, MVP = (a); §3 replaced with simple priority stack; §5 decision table; codebase note on missing variety setting. Status → `review`. |
