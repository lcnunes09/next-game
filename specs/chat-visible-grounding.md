# Spec: Chat grounding you can see, a genre list from real data, and a chat that learns

> **Status**: `approved` for phases 1 to 4 and for the learning system L1 to L4 (owner decisions in section 5); streaming is skipped; the open questions in section 5 gate only the parts marked "asks"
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

- [ ] A local learning system (section 3b): the player can rate and correct answers, and the chat gets measurably better from that, without anything leaving the machine.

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
| Logging and learning | One log line | Structured log line with counts only | Local tables in the player's own database: turns, feedback, a personal glossary, quality reports | **C (owner's decision, 2026-12-23)** | Counts alone cannot teach the chat anything. Everything stays in the player's database (inside the existing backups), is switchable and deletable, and never feeds an answer except through the validated paths in 3b. |

### 3b. The learning system

Everything is local: tables in the player's PostgreSQL database, no network call, no dependency, no text in the repository. It adds four things.

1. **Capture.** With learning on, each answered turn is stored (`chat_turns`: question, answer shown, `source`, dropped count, selectors fired, timings, model name, thread id) and the answer gets a thumbs up, a thumbs down and a "this is wrong" note (`chat_feedback`: rating, optional correction text, optional expected game or figure). Turns of threads the player deletes are deleted too.
2. **Personal glossary.** Words the player uses that the chat could not map (a nickname, a series, a genre word that exists nowhere) are suggested from unrecognised-filter hits and corrections ("by deckbuilder I mean games tagged card battler"). A glossary entry only maps a word to a filter the selectors already understand (a genre, status, platform or a game in the library). It is applied only after the player confirms it, and it can never add a fact, a number or a name: the validator still checks every answer against the computed facts.
3. **Offline evaluation.** A command exports the stored turns, with names and numbers replaced by placeholders, into golden-question candidates in a local folder outside the repository. The harness (`backend/tests/chat/`) replays them, so a change to selectors, prompt wording or retrieval is scored before it reaches answers, and a candidate becomes a repository case only after the player has removed anything personal.
4. **Quality report.** The Settings page and a command show, per week: turns, corrected-answer rate, facts-only rate, thumbs up and down, top unrecognised words, and the slowest turns, so "better" is a number.

Guardrails (each has a test): a switch turns learning off (default on, as the owner asked; the choice is explained in the README privacy section); view and delete are one command and one Settings button, and delete really removes the rows; the tables are in the database, so `next-game backup`, `backup restore`, `backup wipe` and the db-guard treat them like any other data; no learned item can add or change a fact, a figure or an allowed name; library text and learned text stay inside the `<library_facts>` fence and are cleaned like any third-party text; a glossary entry is never applied unconfirmed; nothing from `chat_turns` is written into the repository or a log line.

Constraints: the response shape change is additive (`response` stays), the proxy and the page ignore unknown fields, and `docs/chat-testing.md` gains a section for each phase.

---

## 4. Implementation plan

### Phase 1 — Say how the answer was made (done)
**Goal**: the player can tell a checked or fact-only answer from a plain one.
**Changes**: `chat()` returns text plus `source` and `dropped`; `ChatResponse` gains `source` and `dropped_sentences`; the page shows the badge; one structured log line.
**Test plan**: unit tests for each source; harness cases (fabricated reply gives `model_checked`, all-dropped with fact lines gives `facts_only`, all-dropped without them gives `unreliable` and the badge says no answer is shown rather than "plain facts"); page test for the badge text.

### Phase 2 — Genre vocabulary from the library (done)
**Goal**: any genre, theme or tag in the library filters.
**Changes**: `detect_genre` takes the vocabulary built from `rows` (normalised, plural-aware) plus the synonym table; the unrecognised-filter note stays for words in no source.
**Test plan**: a library with a "Deckbuilder" tag answers "my deckbuilder games"; synonyms still work; a word not in the library is still reported.

### Phase 3 — Direct answers for single aggregates
**Goal**: counts, totals and top lists without a model call.
**Changes**: intent table in `chat_grounding` (owned, total hours, status counts, rated, wishlist, most played, highest rated); the router skips the model and returns `source: facts_only`-style `direct`.
**Test plan**: each intent from the golden set returns exactly the fact line; a two-intent or unsure question still calls the model.

### Phase 4 — Cards and Retry (done)
**Goal**: referenced games as cards; Retry on a failed turn; a stage hint.
**Changes**: `referenced_games` built from the names the answer survives with; page component modelled on `MoodResultCard`.
**Test plan**: cards match the facts; no card for a dropped name; Retry re-sends once and never duplicates the turn.

### Phase L1 — Capture and feedback (learning)
**Goal**: store turns and let the player rate and correct them, behind a switch.
**Changes**: migration for `chat_turns` and `chat_feedback`; a setting `chat_learning` (default on) in the user's settings; router writes a turn after the answer; `POST /api/llm/chat/feedback`; thumbs and "this is wrong" controls on each answer; `next-game chat-data status|off|on|export|delete` with help and an example; README privacy section.
**Test plan**: nothing is stored when off; delete removes turns and feedback; a deleted thread deletes its turns; backup and restore keep the rows; the command help lists every subcommand.

### Phase L2 — Personal glossary
**Goal**: the chat learns the player's own words.
**Changes**: `chat_glossary` table; suggestions from unrecognised words and corrections; a confirm step in Settings; `detect_genre` and the unrecognised-filter check consult confirmed entries.
**Test plan**: a confirmed word filters like its target; an unconfirmed one does not; an entry can only point at a genre, status, platform or library game; a glossary entry cannot make a fabricated number pass.

### Phase L3 — Offline evaluation and growing the golden set
**Goal**: stored turns improve the tests, not the answers directly.
**Changes**: `next-game chat-data export` writes anonymised candidates to a local folder; the harness replays them (`-m learned`, skipped when the folder is absent); documentation of the review step before any case enters the repository.
**Test plan**: the export contains no game name or figure; the replay fails when a validator is removed.

### Phase L4 — Quality report and retrieval tuning
**Goal**: show whether the chat is getting better, and tune only what the offline score supports.
**Changes**: weekly report on Settings and in `chat-data status`; selector and prompt changes are made only when the replay score does not drop.
**Test plan**: report numbers match seeded turns; a change that lowers the replay score is rejected by a test.

---

## 5. Decisions and open questions

Decided by the owner on 2026-12-23: genre vocabulary from the library plus synonyms (yes); a badge for corrected or facts-only answers (yes); direct answers for single aggregates (yes); up to five game cards (yes); streaming skipped for now; and "counts only" logging replaced by the learning system in 3b.

Open, with a recommendation each (the first three gate phase L1; none blocks phases 1 to 4):

- [ ] **Default for learning**: on from the first run (the owner's wording suggests this, but it stores questions locally), or off until the player turns it on in Settings? Recommend on, with the README paragraph and a one-click off and delete.
- [ ] **Retention**: keep turns forever, or delete turns older than a chosen age (for example 12 months)? Recommend a default of 12 months, adjustable, with delete-all always available.
- [ ] **What a correction can be**: free text only, or free text plus a pick of the right game or figure? Recommend free text plus an optional game pick, because the pick makes an exact test case.
- [ ] **Export review**: candidates go to `~/next-game-chat-review/` (outside the repository, like the backups). OK, or another folder?
- [ ] **Glossary scope**: only genre, status, platform and game-nickname mappings (recommended), or also free "when I say X, show Y" rules? The second is more powerful and easier to get wrong.
- [ ] **Using feedback to rank or hide examples in answers** (for example prefer lists the player liked): recommend not in this spec; revisit once the quality report shows enough data.

---

## 6. Change log

| Date | Change | Author |
|---|---|---|
| 2026-12-23 | Initial draft: design choices, phases and the owner's decisions | Claude Sonnet 5.5 |
| 2026-12-23 | Owner decisions recorded; added the local learning system (3b, phases L1 to L4) and its open questions | Claude Sonnet 5.5 |

## Learning from use (L1: local capture and feedback)

Decisions, each easy to change later:

| Question | Default | Where to change it |
|---|---|---|
| Learning on or off | On, per account; `next-game chat-data off` / `on` | `users.chat_learning` |
| Retention | 12 months, pruned when a turn is saved | `CHAT_LEARNING_RETENTION_MONTHS` |
| What a correction holds | Free text (500 characters) plus an optional game from the answer | `services/chat_learning.py` |
| Review and export | `next-game chat-data export [folder]`, default outside the repository; no ids, thread ids or paths in the file | `services/chat_data_cli.py` |
| Personal glossary | Later phase; limited to genre, status, platform and game nicknames | not started |
| Ranking from feedback | None yet | not started |

Rules: everything stays on this machine; nothing stored is ever read back into an answer, so it cannot override a validated fact; deleting a saved chat deletes its turns; the tables are part of the normal database backups.

## Learning from use (L2 part a: glossary storage and rules)

A glossary entry maps a short phrase the player uses (2 to 40 letters, digits and spaces; apostrophes and hyphens are accepted and dropped, so "co-op" is stored as "co op") to exactly one fixed thing: a genre or tag the library already has, one of the five statuses, one known platform, or one game the player owns. Rules enforced when saving: the target is never free text; the library's own genre words, the app's built-in status, platform and genre words and exact game titles always win and an entry that would shadow one is refused; a phrase can be used once; at most 100 entries per player; nothing is saved while learning is off; `chat-data delete` removes the glossary with the turns. An entry whose game or genre has left the library is listed as "no longer matching". This part stores and checks entries only; applying them to a question is a later step, so no answer changes yet.

## Learning from use (L2 part b: applying the glossary)

When learning is on, the player's glossary phrases are replaced, in the copy of the question used to choose facts, by the words the chat already understands: a status becomes its built-in wording, a platform its key, a genre `<genre> games`, a nickname the exact title of the owned game. The replacement is always a fixed value looked up at that moment, never the stored text; an entry that went stale or now collides with a built-in word or a game title is skipped. The model still receives the question as the player wrote it and the facts as computed, so an entry adds no fact and the validator is unchanged. With learning off, or no entry used, grounding is byte-for-byte what it was (tests replay the whole golden set to show it). A question that used an entry records `glossary` among its fired selectors. The question is scanned once: text inside an owned game title is never rewritten, a replacement is never rewritten again, and a failure in this step leaves the question unchanged.

## Learning from use (L2 part c: suggestions and the word list)

When the chat does not recognise a word the player used and learning is on, the response carries `suggest_word` (never sent to the model, and not offered for a word already saved). The page then asks whether to remember it. Nothing is saved until the player picks what the word means from fixed lists (a genre or tag, a status, a platform, or a game named in that answer) and presses Save; "No thanks" dismisses it. A "My words" dialog lists the saved words with a remove button, and says so when learning is off. The endpoints are `GET/POST/DELETE /api/llm/chat/glossary`; a refused save returns a plain message.

## Learning from use (L2 part d: command line)

`next-game chat-data glossary` lists the saved words, `glossary delete <word>` removes one, `glossary clear` removes all after the player types `clear`. `chat-data status` and `chat-data delete` also report the glossary count.
