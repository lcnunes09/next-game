# Spec: Chat grounding you can see (and a genre list from real data)

> **Status**: `review` — design only; nothing here is built until the owner answers section 5
> **Area**: `full-stack`
> **Last updated**: 2026-12-23

Builds on `grounded-chat.md` (the facts, the validators) and answers improvement 10 of the chat assessment of 2026-12-23, plus the "genre list from the database" half of improvement 5.

---

## 1. Problem / motivation

**Invisible grounding.** The chat checks every personal answer against the library, drops sentences that carry numbers or game names it was not given, and falls back to plain fact lines when nothing survives. The player sees none of it: a corrected answer looks the same as an untouched one, a fallback looks like the model speaking, and the response is only `{response}`. Nothing is kept for tuning beyond one log line. Two ideas from the first spec are still open: structured `referenced_games` rendered as cards (the `MoodResultCard` pattern) and answers without the model for pure aggregate questions. Streaming, a retry control and a progress hint are also missing.

**A hand-written genre list.** `_GENRE_TERMS` in `services/chat_grounding.py` maps about 100 words a player might use to substrings of IGDB genres, themes and Steam tags. A genre that exists in the player's library but not in that list was silently treated as "no filter" until the 2026-12-23 change started reporting it ("I don't recognise 'deckbuilder'"). Reporting is honest but still a miss: the library has the data.

---

## 2. Requirements

### Must-have
- [ ] The response says how the answer was produced: `source` (`model`, `model_checked` when sentences were dropped, `facts_only` when it is the fact lines), and how many sentences were dropped.
- [ ] The page shows a small, plain-text badge when an answer was corrected or is facts only, with one line saying why.
- [ ] A genre, theme or tag that exists in the player's own library is a usable filter without anyone editing a list.
- [ ] Every new behaviour has its test first, and the golden set in `backend/tests/chat/` gets cases for it.

### Nice-to-have
- [ ] `referenced_games` (id, name, status, hours, rating, cover) for the games the answer names, rendered as up to five cards under the answer.
- [ ] Pure aggregate questions ("how many games do I own?") answered without the model.
- [ ] A Retry control on a failed turn and a progress hint while the model works.
- [ ] Streaming for general (non-personal) answers.

### Out of scope
- Streaming personal answers token by token (see the table: the validator needs the whole text).
- Storing the player's questions and answers in the database for analysis.
- A second model call to classify intent.

---

## 3. Architectural considerations

| Decision | Option A | Option B | Option C | Recommended | Reason |
|---|---|---|---|---|---|
| Genre vocabulary | Keep the hand list, add words as they are noticed | Build the vocabulary from the library's own genres, themes and tags | B for the words, plus a small hand table only for synonyms ("rpg" means "role playing", "soulslike" has two spellings) | **C** | The library already holds the real words and is in memory for every question (`load_library_snapshot`), so no extra query; synonyms are the only thing data cannot know. Catalog-only genres stay a catalog question. |
| Showing a correction | Nothing (today) | Badge + tooltip on corrected or facts-only answers | A diff of what was removed | **B** | The player learns when to trust the text without reading a diff; the dropped sentences themselves are never shown (they are the fabricated part). |
| Game cards | Names only | Cards under the answer from facts the backend already holds | Cards instead of text | **B** | Cards come from the same rows as the facts, so they cannot disagree with the answer; text stays for accessibility. |
| Aggregate questions | Always ask the model | Answer directly when exactly one aggregate intent is recognised with high confidence, else ask the model | Always direct | **B** | Instant, exact and works when the model is cold; unsure phrasing falls through to the model, so brittleness costs speed, never correctness. |
| Streaming | None | Stream general answers only; personal answers wait for validation and show a stage hint | Stream everything and replace the text when validation finishes | **B, later** | Option C would show unvalidated numbers for seconds and then change them, which is the failure the chat exists to prevent. |
| Retry | None | A Retry button on a failed turn (re-sends the same question) | | **B** | Small, and removes the retype after a timeout. |
| Logging | One log line | Structured log line with selectors and drop counts (no question text) | Table of questions and answers | **B** | Enough to see which questions get corrected; no personal text stored. |

Constraints: the response shape change is additive (`response` stays), the proxy and the page ignore unknown fields, and `docs/chat-testing.md` gains a section for each phase.

---

## 4. Implementation plan

### Phase 1 — Say how the answer was made
**Goal**: the player can tell a checked or fact-only answer from a plain one.
**Changes**: `chat()` returns text plus `source` and `dropped`; `ChatResponse` gains `source` and `dropped_sentences`; the page shows the badge; one structured log line.
**Test plan**: unit tests for each source; harness cases (fabricated reply gives `model_checked`, all-dropped gives `facts_only`); page test for the badge text.

### Phase 2 — Genre vocabulary from the library
**Goal**: any genre, theme or tag in the library filters.
**Changes**: `detect_genre` takes the vocabulary built from `rows` (normalised, plural-aware) plus the synonym table; the unrecognised-filter note stays for words in no source.
**Test plan**: a library with a "Deckbuilder" tag answers "my deckbuilder games"; synonyms still work; a word not in the library is still reported.

### Phase 3 — Direct answers for single aggregates
**Goal**: counts, totals and top lists without a model call.
**Changes**: intent table in `chat_grounding` (owned, total hours, status counts, rated, wishlist, most played, highest rated); the router skips the model and returns `source: facts_only`-style `direct`.
**Test plan**: each intent from the golden set returns exactly the fact line; a two-intent or unsure question still calls the model.

### Phase 4 — Cards and Retry
**Goal**: referenced games as cards; Retry on a failed turn; a stage hint.
**Changes**: `referenced_games` built from the names the answer survives with; page component modelled on `MoodResultCard`.
**Test plan**: cards match the facts; no card for a dropped name; Retry re-sends once and never duplicates the turn.

### Phase 5 — Streaming general answers (only if wanted)
**Goal**: faster first words for answers with no personal data.
**Test plan**: a question that turns personal mid-thread is never streamed.

---

## 5. Open questions (the owner decides)

- [ ] **Genre vocabulary**: take option C (words from the library plus a small synonym table)?
- [ ] **Badge**: show a small "corrected" or "from your library data only" badge, or keep corrections silent?
- [ ] **Direct answers**: answer single-aggregate questions without the model (instant and exact), or always go through the model for a conversational tone?
- [ ] **Cards**: show up to five game cards under answers, or text only?
- [ ] **Streaming**: skip it, stream general answers only (recommended if at all), or stream everything (not recommended)?
- [ ] **Logging**: keep only the structured log line (recommended), or store questions and answers for tuning?

---

## 6. Change log

| Date | Change | Author |
|---|---|---|
| 2026-12-23 | Initial draft: design choices, phases and the owner's decisions | Claude Sonnet 5.5 |
