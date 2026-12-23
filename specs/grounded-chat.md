# Spec: Grounded Chat

> **Status**: `done` — Phases 1–3 shipped; nice-to-have items (structured `referenced_games`, LLM-free aggregate answers) remain open
> **Area**: `full-stack`
> **Last updated**: 2026-12-20

---

## 1. Problem / motivation

The AI chat (`POST /api/llm/chat`, the Chat page) answers questions about
the player's own library wrongly, and always in the same way. Against a
real 304-game account it said the player owns "10 games", has "over 50
hours" in a game with 225.7h, has played "approximately 200-250 hours"
in total (real: 4005.5h), does not own a game sitting paused in the
library at 5.5h, has "9 games" in a 132-game backlog, and rates a game
"9.5/10" that carries no rating at all.

Root cause: the endpoint hands the model ONE line of context — the bare
titles of the ten most-played games, with no hours, status, ratings, or
totals — and no conversation history, then returns the model's text
unvalidated. Every number the model states about the library is
therefore a guess. The two sibling LLM features already learned this
lesson (`generate_grounded_explanation`'s numeric/attribution guards,
`mood_search`'s tagged candidates + deterministic validation); chat
never got any of it.

This spec makes the model a paraphraser of facts the backend computed,
never a source of them.

---

## 2. Requirements

### Must-have
- [ ] A library question is answered from real, deterministically
      computed facts: totals (games owned, hours, status counts, rated,
      wishlist), most played, highest rated, most recently played.
- [x] A specific title the player asks about is looked up in their
      library/wishlist and its real status, hours, rating and last-played
      date are given to the model (Phase 2).
- [x] A genre x status question ("RPGs in my backlog") is answered with a
      real count and real examples (Phase 2).
- [ ] The answer to a personal-data question never states a number that
      was not in the facts given — such a sentence is dropped, and an
      all-dropped answer falls back to the deterministic fact lines, never
      to the fabricated text.
- [ ] Follow-up questions use the thread's prior turns.
- [ ] General gaming questions still work, unvalidated.

### Nice-to-have
- [ ] Structured `referenced_games` in the response, rendered as real
      cards in chat (the `MoodResultCard` pattern).
- [ ] A direct, LLM-free answer for pure aggregate questions.

### Out of scope
- Cleaning or fencing the earlier turns sent as history. They come from the
  player's own browser, carry no tools, and their numbers are never treated
  as known (see section 3), so a forged turn cannot make a figure pass.
- A second LLM round-trip per message (intent classification or tool
  calling by the model). The model is a local 7B; the design must not
  depend on it being reliable at JSON or function-calling.
- Per-user rate limiting (the shared "ollama" bucket stays).

---

## 3. Architectural considerations

| Decision | Alternative | Chosen | Reason |
|---|---|---|---|
| Fact source | `GET /stats` (`api/stats.py`) | One `UserGame` snapshot per turn (`services/chat_grounding.load_library_snapshot`) | `get_stats` returns a dict on a cache hit and a model on a miss, carries only top-5-played, and title/genre selectors need the full row set anyway; arithmetic is kept identical (`round(minutes/60, 1)`) with a parity test |
| Where facts go | System prompt | The final user message, above the question | Ollama's Mistral template folds the system prompt into the first user turn; with history, system-prompt facts would sit six turns away from the question |
| Question routing | An intent classifier / LLM router | Deterministic fact selectors that each append a block (the `mood_search._requests_catalog_only` shape) | Several may fire, none is exclusive, one LLM call; no dependence on the model |
| Counting failure ("you have 5 games") | Prompt rule only | Totals as digits before any list; a list's length is never written as a digit; a prompt rule; the validator | A counted-up number is not a known number, so the validator drops it |
| Output validation | Reuse `_check_numeric_claims` | New `_check_chat_numbers`: every numeral must appear in the rendered facts | The existing check only covers hours/percent/achievement shapes and returns the original text when everything is dropped, which would re-emit the fabrication |
| Validator scope | Every answer | Only personal-data questions (my/I/backlog/library/wishlist cues) | A general question's correct "3 DLC packs" must not be censored |
| Hidden games | Exclude (Library grid) | Include (matches `GET /stats` and the Library page's Total Games) | One number the player already sees |
| Context window | Ollama default (2048) | `num_ctx` 4096 set explicitly | The default would silently truncate the FRONT of the prompt — the facts |

Validator exemptions are designed in, not discovered live: number words
two…twenty are mapped ("one" is exempt, it is almost always a pronoun);
thousands separators; numerals inside game names the sheet itself wrote;
4-digit years; ISO dates. Numbers in history turns are never "known", so
a pre-fix session containing "you have 10 games" cannot launder itself
through a follow-up.

Budget: sheet ~300-450 tokens, each selector block <=120, rules ~120,
history <=6 turns / 2400 chars, output 400.

---

## 4. Implementation plan

### Phase 1 — Always-on fact sheet, validator, history (PR1, backend)
`services/chat_grounding.py` (snapshot, `render_fact_sheet`,
`build_grounding` -> `GroundingContext`); `ChatTurn` + optional
`ChatMessage.history`; `gaming_chat` builds the grounding and passes
history; `ollama_client.chat` puts facts + question in the last user
message, sets temperature 0.2 / `num_ctx` 4096, logs failures, and runs
`_check_chat_numbers` on personal-data questions.

### Phase 2 — Fact selectors (PR2, backend)
Title lookup against library + wishlist (`igdb_match.normalise` /
`similarity`), genre x status filtered lists, owned-on-subscription
lists, a deterministic "not found" line for an ownership question that
resolves to nothing.

### Phase 3 — Frontend (PR3)
Send the last six non-error turns as `history`; data-aware suggested
prompts; the synthetic error message is never sent back as history.

---

## 5. Open questions

- [ ] Should pure aggregate questions bypass the model entirely once live
      usage shows how the paraphrase behaves?
- [ ] Latency: does the ~1.8k-token prefill on this hardware stay well
      inside the 90s client timeout?

---

## 6. Change log

| Date | Change | Author |
|---|---|---|
| 2026-09-07 | Initial draft, Phase 1 implemented | Claude Fable 5.1 |
| 2026-09-07 | Phase 2 implemented: title lookup, genre x status, subscription, not-found line | Claude Fable 5.1 |
| 2026-09-07 | Phase 3 implemented (frontend history); follow-up: a pronoun ("have I finished it?") resolves to the game named in the previous turn, and a question about one game no longer injects a status list | Claude Fable 5.1 |
| 2026-09-07 | Follow-up: a platform word ("PlayStation", "PS5", "Xbox", "Steam") filters the library like genre/status already did, and "recently"/"lately" sorts that filtered list by last played instead of playtime | Claude Fable 5.1 |
| 2026-09-07 | Follow-up: a scoped question (genre/status/platform) now restricts which game names the answer may use, since the model was found citing a real but out-of-scope game's real numbers; a deterministic answer built from the actual matches is the fallback when the model's own answer is fully discarded | Claude Fable 5.1 |
| 2026-09-07 | Follow-up: a title named in the question that isn't in the library or wishlist is now looked up against the whole catalog, so "what do you know about X" gets a real answer for any catalog game, not silence or a "not found" line | Claude Fable 5.1 |
| 2026-12-23 | Test harness added (`backend/tests/chat/`, `docs/chat-testing.md`): golden questions, prompt size, error paths, hostile input, validator properties, opt-in real-model run. Known gaps are recorded as strict expected failures, to be fixed one by one | Claude Sonnet 5.5 |
| 2026-12-23 | Error states: when the model is unreachable the endpoint answers 503, when it is too slow 504 (neither names an address, neither is kept as thread history); an empty model reply becomes a plain "try again" message; an empty turn in history no longer fails the request; the page shows one message per cause and stops input at the 500 character limit | Claude Sonnet 5.5 |
| 2026-12-23 | Validation: a follow-up with no first-person word is checked when it filters by status or platform, pulls in the player's own rows, or follows a personal question; an hours figure must be one the facts state (a close figure passes only with a rounding word such as "about", within 5%), and when a game is named it must be that game's hours or a library-wide one; a count is no longer "known" because it equals an hours figure; Nintendo Switch is a platform word; a genre or platform word the assistant cannot filter by is reported instead of silently covering the whole library; "X, do I own it?" no longer looks up "it"; game names, tags and descriptions are flattened to one line and the facts are fenced in `<library_facts>` with a rule that they are data | Claude Sonnet 5.5 |
| 2026-12-23 | Long and slow threads: an answer stopped by the length limit ends on its last whole sentence and says it was cut short; the page gives up after 100 seconds, has a Stop button, and keeps stops and failures out of history; a pronoun can point at a game named up to ten turns back, including a catalog game; a saved thread is capped at 500 messages and a 200 character title. The chat already takes the interactive lane of the shared model bucket, so a background batch cannot starve it (the wait behind a running batch is Ollama's own queue) | Claude Sonnet 5.5 |
| 2026-12-23 | Review follow-ups: bare "switch games" is no longer the Nintendo Switch ("Switch 2" is); a series or developer word ("Zelda", "FromSoftware") is not reported as an unrecognised filter; fact text is capped in length and loses zero-width and direction-override characters; an hours figure is matched to the longest game name named, on word boundaries | Claude Sonnet 5.5 |
| 2026-12-23 | Stop is real: a chat request carries a handle (`llm/chat_call.py`) that shuts down its sockets, so Ollama sees the dropped connection and stops generating, and the endpoint cancels the model call when the browser disconnects; a timeout starts the model loading again; a thread longer than the six turns the model sees gets a deterministic "topics so far" line (games and filters named in older questions, never a number); a list number or an abbreviation ("2.", "e.g.") no longer counts as a sentence end; the page returns focus to the input, announces stop, timeout and answer in a polite live region and says when it is still working | Claude Sonnet 5.5 |
| 2026-12-23 | The Next proxy route passes the browser's abort signal to the backend (a stop answers 499, not a backend failure), so Stop reaches the model end to end | Claude Sonnet 5.5 |
| 2026-12-23 | The response says how the answer was made (`source`: model, model_checked, facts_only, notice; `dropped_sentences`) and the page shows a short note under a corrected or facts-only answer (specs/chat-visible-grounding.md, phase 1) | Claude Sonnet 5.5 |
| 2026-12-23 | A plain count or total (games owned, hours, rated, wishlist, a status count, most played, top rated) is answered from the rows without calling the model: `source` is `direct`, no model slot is taken, and any extra word, title, genre, platform or earlier-turn reference sends the question to the model as before; status words only count beside a status question, never beside \"own\" or \"have\"; \"highest rated\" says it is by the player's own rating; the AI switch still applies; the library is read before a model slot is requested, which is fine for one player | Claude Sonnet 5.5 |
| 2026-12-23 | A question about one named game ("have I finished X?", "how long have I played X?") is answered from that game's own row, so a status is never restated by the model; an ordinary question word ("long", "played") no longer matches a title by itself, and a word inside a game's own name ("Simulator") is not read as a genre filter | Claude Sonnet 5.5 |
| 2026-12-23 | "Last two weeks" is answered from Steam's own two-week minutes, and "last week" / "last month" from each game's last-played date (seven and thirty days), without the model; the answer says it has dates only, not hours per week, and says so when nothing falls in the window | Claude Sonnet 5.5 |
| 2026-12-23 | "Top N most played" (up to ten), "which genres do I play most" (hours per genre, a multi-genre game counts toward each, and the answer says so) and "which of those are RPGs?" (only games named in the previous answer) are answered from the rows without the model; any extra request in the question goes to the model | Claude Sonnet 5.5 |
| 2026-12-23 | A message with no letter or digit (spaces, emoji, punctuation) and a request to print the assistant's own instructions get a fixed reply with no model call; an answer that quotes a rule line of the instructions or names an internal fact block is replaced by a plain refusal (`llm/chat_guard.py`) | Claude Sonnet 5.5 |
| 2026-12-23 | A recommendation question ("what should I play", "recommend", "something like X") gets a block of up to ten candidates from the library (playing, paused, then backlog, by name; never played or abandoned, never the game it is "like"), narrowed by any genre, status or platform in the question; any valid candidate may be named, and a sentence naming any other library game is removed, in which case the answer falls back to the candidate list; with no candidate the model is not asked ("Nothing unfinished in your library right now"). Known limits: a game outside the library, a hidden library game named by the model, and the wording of why a game suits the player, are not checked; hidden games are never candidates |
| 2026-12-23 | An answer carries up to five library games it names (`games`: name, status, hours, cover), built from the text the player sees, and the page shows them as small cards; a failed turn that is not a stop offers "Try again", which replaces the failed turn and its question instead of repeating them | Claude Sonnet 5.5 |
| 2026-12-23 | A message with no letter or digit (spaces, emoji, punctuation) and a request to print the assistant's own instructions get a fixed reply with no model call; an answer that quotes a rule line of the instructions or names an internal fact block is replaced by a plain refusal (`llm/chat_guard.py`); the blank-message and instructions replies need no model, so they are given even when the AI switch is off. Requests are matched after Unicode normalisation (lookalike letters, accents, hyphens and spacing) in English, Spanish, French, German and Portuguese; paraphrased or indirect requests that avoid every listed phrase are a known limit; an answer counts as a leak when it repeats eight words in a row from the instructions or contains the internal fact fence | Claude Sonnet 5.5 |
| 2026-12-23 | "Top N most played" (up to ten), "which genres do I play most" (hours per genre, a multi-genre game counts toward each, and the answer says so) and "which of those are RPGs?" (only games named in the previous answer) are answered from the rows without the model; any extra request in the question goes to the model; ties are ordered by name; the Stats page counts games per genre while the chat counts hours, so the two lists can differ | Claude Sonnet 5.5 |
| 2026-12-23 | "Last two weeks" is answered from Steam's own two-week minutes, and "last week" / "last month" from each game's last-played date (rolling seven and thirty days in UTC; "this week" and "this month" go to the model), without the model; the answer says it has dates only, not hours per week, and says so when nothing falls in the window | Claude Sonnet 5.5 |
| 2026-12-23 | Genre, theme and tag words come from the player's own library (plural-aware, three to thirty characters) with the hand-written synonyms on top; a library-only word filters only right before "game(s)" or after "tagged"/"genre", matches whole words in a game's tags ("war" is not "Star Wars"), and everyday words (classic, dark, relaxing, casual, cute) never filter on their own; a word in no game is still reported | Claude Sonnet 5.5 |
| 2026-12-23 | Cards match a name only as written: a one-word title needs its exact capitalisation and gets no card as the first word of a sentence when it is also an everyday word (a short list in `chat_grounding._COMMON_TITLE_WORDS`, to extend as needed); a name followed by a number, roman numeral or capitalised subtitle ("Hades II", "Half-Life 2: Episode One") is a different title and does not card the owned base game; longer names match first. "Try again" is offered only when sending the same message again can work (not for AI off or a too-long message). |
| 2026-12-23 | A one-word everyday title directly followed by a colon (the app's own list line, "- Control: 12.5h") keeps its card even at the start of a line. The feedback buttons say so when learning was turned off after the answer was shown. |
| 2026-12-23 | Glossary entries are applied when choosing facts (see specs/chat-visible-grounding.md, L2 part b); questions that use no entry are unchanged. |
| 2026-12-23 | `next-game chat-data report` shows how the chat is doing from the stored turns, as figures only (answers by kind, share with a sentence removed, share that fell back to facts, thumbs, slowest answers, fact selectors used). Read-only; it never shows question or answer text and does not change any answer. |
| 2026-12-23 | `next-game chat-data candidates` saves the questions whose answers had trouble (a note, a thumbs down, a fallback to facts, a removed sentence), worst first, without answers or ids, to a folder outside the repository, so they can be reviewed and rewritten as golden cases (docs/chat-testing.md). Read-only; nothing stored is read back into answers. |
