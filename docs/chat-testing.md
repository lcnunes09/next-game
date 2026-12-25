# Testing the AI chat

The chat answers questions about a player's library, so its tests check three things: the facts reach the model, a true answer reaches the player, and an invented number never does. The model is the one part nobody controls, so most tests replace it with a script, and one opt-in set runs the same questions against the real local model.

## What runs where

| Layer | Where | Model | Runs by default |
|---|---|---|---|
| Golden questions (40) | `backend/tests/chat/test_golden_questions.py` | scripted | yes |
| Prompt size against the context window (5 and 300 games, longest history) | `test_prompt_size.py` | scripted | yes |
| Model down, slow, empty reply, over-long input | `test_error_paths.py` | scripted | yes |
| Hostile text in the question, a game name or history | `test_hostile_input.py` | scripted | yes |
| Validator properties (any reply, any history) | `test_validator_properties.py` | none | yes |
| Known gaps in the answer checks | `test_validation_gaps.py` | none | yes |
| Stop, disconnect and dead model mid-request (`tests/unit/llm/test_chat_call.py`, real sockets to a local slow server) | `test_chat_call.py` | none | yes |
| The golden questions on a real model, with timings | `test_live_model.py` | real | no, opt-in |

A test marked `xfail(strict=True)` describes a behaviour that is wrong today. The change that fixes it removes the mark, so a fix that does not work, or a mark nobody removed, fails the suite.

## Running them

```bash
cd backend
python -m pytest tests/chat -q          # everything except the live set
```

From the repository root, `npm run test:chat` does the same.

### Against the real model (on the machine that runs Ollama)

```bash
cd backend
LIVE_OLLAMA_URL=http://localhost:11434 LIVE_OLLAMA_MODEL=openhermes \
  python -m pytest tests/chat -m live_model -s
```

`LIVE_OLLAMA_MODEL` is optional (the configured model is used otherwise). Each case prints the question, the answer and the wait in seconds, and fails if the model call raised any error, the answer is empty, or the wait passes the app's 90 second client timeout. Save the lines of any case that looks wrong: the question, the facts sent and the answer become a new golden case.

## Finding new golden cases from real use

`next-game data chat candidates` saves the questions that went badly (a "this is wrong" note, a thumbs down, a fallback to plain facts) to a file outside the repository, worst first. Read it, pick the ones worth keeping, and turn each into a golden case as below. The file holds the player's own words and may name games from their library: never copy it into the repository. Rewrite the question with made-up titles, and take the expected figures from `LibraryTruth`, not from the stored answer. Nothing in that file is ever read by the app, so a note cannot change an answer.

## Adding a golden case

Add a `GoldenCase` to `backend/tests/chat/golden.py` with the question, the facts the prompt must contain, a true reply and, if the default invented reply does not fit, a fabricated one. Expected figures come from `LibraryTruth` (computed from the seeded rows), never copied from the app's output. Write the case first and watch it fail before changing the app.

## The test model

`FakeOllama` (in `backend/tests/chat/support.py`) takes a fixed reply, a list of replies, or a function of the messages sent; it can raise an error and it records every call. A slow model is recorded as `simulated_seconds` and never slept, so the suite stays fast. `seed_library` builds a library of any size with unique, digit-free titles so name matching is never decided by a number in a title.
