# Spec: Grounded gift picks and profile answers in the chat

> **Status**: `in-progress` — picks and profile shipped; clarifying questions for gift requests built (chips in the chat page follow); the vague "what should I play" question is not built yet
> **Area**: `backend`
> **Last updated**: 2026-12-24

Builds on `grounded-chat.md` and `chat-visible-grounding.md`. Design note with the owner-facing wording: project file `notes/grounded-chat-design.md`.

---

## 1. Problem / motivation

Two live transcripts showed the same weakness: the local model is trusted with things it cannot do reliably.

**Gift, buy and "something new" questions.** A request for the top 5 games to be gifted returned 3. A "you're right" follow-up repeated those 3 and added 2. A game the player owns and has played for 90 hours was suggested. A game outside the library was suggested without saying so. Each reason was generic and named one game. The chat only had a path for "what should I play from my own backlog"; a question about games the player does not own had no data behind it, so the model wrote names from memory.

**Profile questions.** "How do you see my game profile? Write at least 2 paragraphs" returned totals plus guesses ("varied gaming schedule", "values exploration, creativity and immersion") with no genre, status split, ratings gap or recent activity.

---

## 2. Requirements

### Must-have
- [x] The count asked for is the count given. If fewer games exist, the answer says how many it found and never pads.
- [x] A game the player owns is never picked, whichever row or title spelling the catalog uses.
- [x] With a fixed library and fixed content scores, the chat picks equal the Discover top N in the same order; a dismissed, hidden or edition-of-owned game appears in neither (`test_pick_parity.py`).
- [x] Every pick says it is not in the library.
- [x] Every reason is built from the player's own rows: genre hours and game count, and the closest owned game with its real hours and status.
- [x] A follow-up ("give me 3 more", "I asked 5, you shared 3", "you're right") never repeats a game already named in the thread; a short list is completed, keeping what was already given.
- [x] A message holding both a profile and a gift question gets both answers, profile first.
- [x] "I already have X" refreshes the list without X; games named in earlier model-written answers are not repeated.
- [x] More than 10 picks is said plainly ("at most 10 at a time"), never silently cut.
- [x] A profile answer states top genres and themes with hours, most played games, the status split, the backlog by genre, how many games are rated (or that none are), recent activity and platforms. It honours the paragraph count asked for, and names what the data cannot show.
- [x] A pick's reason is the ranker's own: its closest library game (with real hours and status, "only a loose match" when the comparison is weak) and the "Strength N%" Discover cards show (a quality and fit score, not similarity). With no theme data the ranker cannot compare, so no closeness is claimed. The genre sentence is the fallback when the ranker gave no explanation.
- [x] A gift, buy or "something new" request that names no platform and no "more of what" (in the message or earlier in the thread) gets one message with at most two questions, written by the backend from the library, with up to four tap chips (platforms, top genres, "Just pick for me"). No model call. It asks once per thread, and never for a fact, a count, the profile, a follow-up or a message that says "just pick".
- [x] After one answer, or "just pick" or "not sure", the list is given and ends with what was assumed. A platform answer keeps games on it (games with no platform data are kept and counted); a genre answer keeps games of that genre. A reply counts as the answer only when it is short (12 words or fewer) and has no question or command form ("?", how, which, what, is, show, list ...) and says a platform, a genre, "just pick" or "not sure"; any other reply is a new message and is answered normally.
- [x] "you're right, more please" in one message gives more picks, like each phrase alone.
- [ ] Clarifying question for a vague "what should I play" (mood, time, genre) with several plausible directions in the library.

### Known gaps
- Gift intent is matched by phrase (gift, present for, to ask for, birthday, christmas, buy, new game). Other wordings go to the model.
- Earlier model-written lists are excluded by catalog name match in the thread text, so a title the catalog lacks cannot be excluded or repeated by name.

- A follow-up is a short message (10 words or fewer) that opens like one, right after one of our lists or a gift question; "tell me more about my backlog" is a new question. "I already have X" counts only when X is a game in the library.
- Birthday and Christmas count only with a gift, present or ask-for word.

### Out of scope
- Letting the model write picks or reasons. These answers are computed, so there is nothing for the number and name validators to catch.
- Prices. The data holds none; budget can only be asked, not applied.

---

## 3. Architectural considerations

| Decision | Alternative | Chosen | Reason |
|---|---|---|---|
| Who writes the pick list | The model with a facts block | The backend (`services/chat_picks.py`) as a direct answer, no model call | A 7B model miscounts, repeats and names owned games; a computed list cannot |
| Where outside-library games come from | The model's memory | `generate_discover_recommendations`, the same ranking as the Discover tab | One ranking, already tuned and diversified; an injectable provider keeps tests free of ML |
| Over-fetching | Ask for exactly N | Ask for several times N, then drop owned and already-shown games | Exclusions would otherwise leave fewer than asked |
| Owned check | Game id only | Game id, hidden rows included, and normalised title | The catalog can hold one title under two rows |
| Profile length | Prompt rule "N paragraphs" | Sections grouped into N paragraphs; never invented to reach N | A computed profile cannot pad with filler |
| Mixed requests ("genres, and what to buy") | Handle the pick part | Leave to the model | The model can answer both parts; the direct path answers only one |

---

## 4. Implementation plan

### Phase 1 — Picks and profile as computed answers (PR 1, backend)
`services/chat_picks.py` and its wiring in `build_grounding`. Tests: `backend/tests/chat/test_gift_picks.py`, `test_profile_answer.py`.

### Phase 2 — Clarifying questions (PR 2, after approval)
See section 5.

---

## 5. Clarifying questions

Built as designed in project note grounded-chat-design.md, on the owner's request to fix the gaps (2026-12-24): ask only for a gift/buy/new request with no platform or "more of what", or a vague "what should I play" with several plausible directions; never for facts or profile; at most 2 questions per turn and one round per topic; shown as a message plus up to 4 tap chips built from the library, no model call; after one answer, or "just pick", answer with stated assumptions. Platform and "more of what" are asked; budget is not (the data holds no prices).

- `services/chat_questions.py` writes the question and chips and applies the answer; `chat_picks.is_fresh_request` says whether a message opens a new request. The chips travel in the `chips` field of the chat response (`label` shown, `message` sent when tapped). The question text starts with "Before I pick", which is how a later turn knows the round happened. It asks once per thread, so a second gift topic in the same thread is answered directly. The text does not mention tapping until the chat page shows chips (Phase 2b).
- Logging: counts only (`asked`, `skipped_just_pick`, `skipped_enough_said`), never text.
- Chat learning and `chat-data delete` behave as for any turn: the question turn is stored only while learning is on and is deleted with the rest.
- Phase 2b (frontend): the chat page shows the chips under the question; until then the question reads fine and a typed answer works.
- Phase 2c (not built): the vague "what should I play" question.

---

## 6. Learning loop and ranker parity (follow-ups from the recommender-practices assessment)

Each item is a small PR. Written 2026-12-24.

### Chat picks recorded and feedback stored (this PR)
- [x] Every new pick the chat lists is saved as a delivery with context `chat`, in list order, so outcome tracking, calibration and retraining count it. Picks kept from an earlier list are not delivered twice. The `chat` context keeps these rows out of Discover's repeat rotation.
- [x] "I already have X" or "not interested in X", naming a pick already shown, stores a `dismiss` for X (same as the Discover dismiss button), drops X and refills the list. Saying it twice keeps one row; an undone dismissal is switched back on. A question ("should I start it?") is not feedback.
- [x] A saving failure is logged and never changes the answer.
- [x] With chat learning off, no delivery and no dismissal is saved; the answer is the same.
- [x] `chat-data delete` (and the retention prune) also remove the chat deliveries and the outcomes measured from them. Chat deliveries are not tied to a thread, so deleting one thread leaves them. Dismissals stay: they are ordinary Discover feedback and cannot be told apart.
- [x] The same picks sent again within 10 minutes (a retry or double send) are not delivered twice.
- [x] Feedback is only the phrase, the shown pick names and filler: "skip to Hades" or "i don't want to wait, tell me more about Hades" go to the model.
- [x] The strength shown with a pick is saved on its delivery, so calibration compares outcomes with what the player saw. A pick with no ranker strength is saved with none.
- [x] Follow-up wording is matched on the whole message: "show me more of my backlog", "keep going with my backlog review", "you are right about Hades" and "I have Hades in my backlog, should I start it?" go to the model.

### Ranker's own reason (next PR)
- [ ] Each pick cites the ranker's closest library game and its match strength; the genre sentence stays as the fallback. The strength shown is stored on the delivery.

### Parity test (third PR)
- [ ] With a fixed library and fixed content scores, chat picks equal the Discover top N in the same order; dismissed, hidden and edition-of-owned games appear in neither.

### Not yet
- Asking the ranker for exactly N with an exclusion list (needs a ranker argument), a cold-start path, and ratings in reasons.
