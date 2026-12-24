"""Clarifying questions before a gift/buy/new request (specs/grounded-chat-picks.md, section 5).

The transcripts these tests come from: a player asked "If one person would gift
me a game, what are the top 5 games you would recommend?" and got a list with no
idea which platform the gift is for or what the player wants more of. The
design (project note grounded-chat-design.md, approved by the owner):

- ask only for a gift/buy/new request that names no platform and no "more of
  what"; never for a fact, a count, the profile, or a follow-up;
- at most 2 questions per turn and one round per topic: after one answer, or
  "just pick", the chat answers and says what it assumed;
- the question and its tap-to-answer chips are written by the backend from the
  library, so there is no model call and no typed text reaches a prompt.
"""
import pytest

from models import Game
from tests.chat.support import FakeOllama, ask, seed_library
from tests.chat.test_gift_picks import GIFT_QUESTION, _catalog, _names, _picks as _numbered, _provider
from tests.conftest import make_game, make_user, make_user_game

pytestmark = pytest.mark.asyncio

ASKING = "Before I pick"


def _picks(text):
    """The listed games only: the questions are numbered too."""
    return [line for line in _numbered(text) if "(not in your library)" in line]


async def _send(client, db, message, *, history=None, provider_games=None):
    fake = FakeOllama("MODEL SHOULD NOT BE USED")
    with _provider(provider_games if provider_games is not None else _catalog(db)):
        response = await ask(client, message, fake, history=history)
    assert response.status_code == 200
    return response.json(), fake


def _turns(*pairs):
    history = []
    for user_text, assistant_text in pairs:
        history += [{"role": "user", "content": user_text}, {"role": "assistant", "content": assistant_text}]
    return history


async def _first_round(client, db, message=GIFT_QUESTION):
    body, fake = await _send(client, db, message)
    return body, _turns((message, body["response"]))


# ── When it asks ───────────────────────────────────────────────────────────

async def test_the_owners_gift_question_gets_questions_not_a_list(client, db):
    seed_library(db, make_user(db), n=12)
    body, fake = await _send(client, db, GIFT_QUESTION)
    assert ASKING in body["response"]
    assert _picks(body["response"]) == []
    assert "not in your library" not in body["response"]
    assert fake.calls == []  # no model call: instant


async def test_it_asks_for_both_when_neither_is_known_and_never_more_than_two(client, db):
    seed_library(db, make_user(db), n=12)
    body, _ = await _send(client, db, GIFT_QUESTION)
    lines = [l for l in body["response"].splitlines() if l.strip().startswith(("1.", "2.", "3."))]
    assert len(lines) == 2
    assert "platform" in lines[0].lower()
    assert "more of" in lines[1].lower()


async def test_it_asks_only_what_is_missing(client, db):
    seed_library(db, make_user(db), n=12)
    body, _ = await _send(client, db, "A friend wants to gift me a game for my PS5, any ideas?")
    text = body["response"].lower()
    assert ASKING.lower() in text
    assert "platform" not in text
    assert "more of" in text


@pytest.mark.parametrize("message", [
    "Gift ideas for my PS5 and I want more RPGs, top 5",
    "What should I buy next on Xbox? Something like Hades",
    "Gift ideas for me, just pick",
    "Surprise me with a game to ask for on my Switch, same kind of games as I play",
])
async def test_it_does_not_ask_when_the_message_already_says_enough(client, db, message):
    seed_library(db, make_user(db), n=12)
    body, _ = await _send(client, db, message)
    assert ASKING not in body["response"]
    assert len(_picks(body["response"])) >= 1


async def test_a_platform_or_taste_said_earlier_in_the_thread_counts(client, db):
    seed_library(db, make_user(db), n=12)
    history = _turns(("I only play on PC and love RPGs", "Nice, that is a lot of hours."))
    body, _ = await _send(client, db, GIFT_QUESTION, history=history)
    assert ASKING not in body["response"]
    assert len(_picks(body["response"])) == 5


@pytest.mark.parametrize("message", [
    "How many hours have I played in total?",
    "Which genres do I play most?",
    "What is my most played game?",
    "How do you see my game profile? Write at least 2 paragraphs",
    "Tell me about my backlog",
])
async def test_it_never_asks_about_facts_or_the_profile(client, db, message):
    seed_library(db, make_user(db), n=12)
    fake = FakeOllama("A normal model answer.")
    with _provider(_catalog(db)):
        response = await ask(client, message, fake)
    assert ASKING not in response.json()["response"]
    assert response.json()["chips"] == []


async def test_a_profile_and_gift_message_gets_both_answers_and_no_question(client, db):
    seed_library(db, make_user(db), n=12)
    body, _ = await _send(
        client, db, "How do you see my game profile in 2 paragraphs, and what should I buy as a gift?")
    assert ASKING not in body["response"]
    assert len(_picks(body["response"])) >= 1


# ── The chips ──────────────────────────────────────────────────────────────

async def test_there_are_at_most_four_chips_and_they_come_from_the_library(client, db):
    user = make_user(db)
    truth = seed_library(db, user, n=12)
    body, _ = await _send(client, db, GIFT_QUESTION)
    chips = body["chips"]
    assert 1 <= len(chips) <= 4
    assert all(set(c) == {"label", "message"} for c in chips)
    genres = {g for game in truth.games for g in game["genres"]}
    library_chips = [c for c in chips if c["label"] != "Just pick for me"]
    assert library_chips, chips
    for chip in library_chips:
        assert any(g in chip["label"] or g in chip["message"] for g in genres) or "PC" in chip["label"] \
            or "Steam" in chip["label"] or "PS" in chip["label"] or "Xbox" in chip["label"], chip


async def test_just_pick_is_always_offered(client, db):
    seed_library(db, make_user(db), n=12)
    body, _ = await _send(client, db, GIFT_QUESTION)
    assert any(c["label"] == "Just pick for me" for c in body["chips"])


async def test_every_chip_answers_the_round_and_gets_a_list(client, db):
    seed_library(db, make_user(db), n=12)
    first, history = await _first_round(client, db)
    assert first["chips"]
    for chip in first["chips"]:
        body, fake = await _send(client, db, chip["message"], history=history)
        assert ASKING not in body["response"], chip
        assert len(_picks(body["response"])) >= 1, chip
        assert fake.calls == []


async def test_a_library_with_no_games_still_asks_with_just_pick(client, db):
    make_user(db)
    body, _ = await _send(client, db, GIFT_QUESTION)
    assert ASKING in body["response"]
    assert [c["label"] for c in body["chips"]] == ["Just pick for me"]


# ── One round per topic, then answer with stated assumptions ───────────────

async def test_after_one_answer_it_lists_and_states_what_it_assumed(client, db):
    seed_library(db, make_user(db), n=12)
    _, history = await _first_round(client, db)
    body, _ = await _send(client, db, "PC, and more of the same", history=history)
    assert ASKING not in body["response"]
    assert len(_picks(body["response"])) == 5  # the original "top 5"
    assert "assum" in body["response"].lower()


@pytest.mark.parametrize("answer", ["just pick", "Just pick for me", "you choose", "surprise me", "no preference"])
async def test_just_pick_answers_with_assumptions(client, db, answer):
    seed_library(db, make_user(db), n=12)
    _, history = await _first_round(client, db)
    body, _ = await _send(client, db, answer, history=history)
    assert len(_picks(body["response"])) == 5
    text = body["response"].lower()
    assert "assum" in text
    assert "platform" in text


async def test_it_never_asks_twice_on_one_topic(client, db):
    seed_library(db, make_user(db), n=12)
    _, history = await _first_round(client, db)
    body, _ = await _send(client, db, "hmm not sure", history=history)
    assert ASKING not in body["response"]
    # And a second gift question later in the same thread is answered too.
    later = history + [{"role": "user", "content": "hmm not sure"}, {"role": "assistant", "content": body["response"]}]
    again, _ = await _send(client, db, "What else should I buy as a gift?", history=later)
    assert ASKING not in again["response"]


async def test_an_unrelated_reply_is_not_swallowed_as_the_answer(client, db):
    seed_library(db, make_user(db), n=12)
    _, history = await _first_round(client, db)
    fake = FakeOllama("A normal model answer about hours.")
    with _provider(_catalog(db)):
        response = await ask(client, "How many hours have I played in total, across every game?", fake, history=history)
    body = response.json()
    assert _picks(body["response"]) == []
    assert "assum" not in body["response"].lower()


@pytest.mark.parametrize("template", [
    "How many hours do I have in {game}?",
    "Which games are similar to {game}?",
    "Is {game} finished?",
    "show my xbox games",
    "What is my most played action game?",
])
async def test_a_question_that_ignores_the_round_is_answered_not_swallowed(client, db, template):
    truth = seed_library(db, make_user(db), n=12)
    _, history = await _first_round(client, db)
    fake = FakeOllama("A normal model answer.")
    with _provider(_catalog(db)):
        response = await ask(client, template.format(game=truth.games[0]["name"]), fake, history=history)
    text = response.json()["response"]
    assert "(not in your library)" not in text
    assert "assum" not in text.lower()


@pytest.mark.parametrize("template", [
    "playtime for {game}",
    "remove {game} from the list",
    "my favourite game is {game}",
    "I'm not sure about {game}",
    "open {game}",
    "hide {game}",
    "sort my library by hours",
])
async def test_an_ordinary_message_that_names_a_game_is_not_taken_as_the_answer(client, db, template):
    truth = seed_library(db, make_user(db), n=12)
    _, history = await _first_round(client, db)
    fake = FakeOllama("A normal model answer.")
    with _provider(_catalog(db)):
        response = await ask(client, template.format(game=truth.games[0]["name"]), fake, history=history)
    text = response.json()["response"]
    assert "(not in your library)" not in text
    assert "assum" not in text.lower()


async def test_a_game_named_with_similar_wording_is_a_taste_answer(client, db):
    truth = seed_library(db, make_user(db), n=12)
    _, history = await _first_round(client, db)
    body, _ = await _send(client, db, f"something like {truth.games[0]['name']}", history=history)
    assert "assum" in body["response"].lower()


async def test_not_sure_with_no_game_named_is_still_a_just_pick(client, db):
    seed_library(db, make_user(db), n=12)
    _, history = await _first_round(client, db)
    body, _ = await _send(client, db, "I'm not sure", history=history)
    assert "assum" in body["response"].lower()


@pytest.mark.parametrize("answer", ["Similar to Hades please", "more action", "on my xbox"])
async def test_a_short_statement_that_names_a_platform_or_taste_still_answers(client, db, answer):
    seed_library(db, make_user(db), n=12)
    _, history = await _first_round(client, db)
    body, _ = await _send(client, db, answer, history=history)
    assert "assum" in body["response"].lower()


async def test_the_question_does_not_promise_buttons(client, db):
    seed_library(db, make_user(db), n=12)
    body, _ = await _send(client, db, GIFT_QUESTION)
    assert "tap" not in body["response"].lower()


async def test_the_platform_answer_narrows_the_list_to_games_on_it(client, db):
    seed_library(db, make_user(db), n=12)
    games = _catalog(db)
    for game in games[:3]:
        game.igdb_platforms = ["Nintendo Switch"]
    for game in games[3:]:
        game.igdb_platforms = ["PC (Microsoft Windows)", "PlayStation 5"]
    db.commit()
    _, history = await _first_round(client, db)
    body, _ = await _send(client, db, "I'll play it on my Switch", history=history, provider_games=games)
    names = _names(body["response"])
    assert set(names) == {g.name for g in games[:3]}
    assert "only found 3" in body["response"]


async def test_the_taste_answer_narrows_the_list_to_that_genre(client, db):
    user = make_user(db)
    truth = seed_library(db, user, n=12)
    genre = truth.games[0]["genres"][0]
    games = _catalog(db, genres=[genre, "Puzzle"])
    _, history = await _first_round(client, db)
    body, _ = await _send(client, db, f"More {genre}", history=history, provider_games=games)
    names = _names(body["response"])
    assert names
    assert all(g.genres == [genre] for g in games if g.name in names)


# ── Fixes in the same area ─────────────────────────────────────────────────

async def test_you_are_right_more_please_in_one_message_gives_more_picks(client, db):
    seed_library(db, make_user(db), n=12)
    games = _catalog(db)
    first, _ = await _send(client, db, "Gift ideas on PC, I want more RPGs, top 3", provider_games=games)
    shown = _names(first["response"])
    history = _turns(("Gift ideas on PC, I want more RPGs, top 3", first["response"]))
    body, fake = await _send(client, db, "you're right, more please", history=history, provider_games=games)
    assert fake.calls == []
    more = _names(body["response"])
    assert more and not set(more) & set(shown)


@pytest.mark.parametrize("message", ["you are right, give me 2 more", "You're right! another please"])
async def test_agreement_before_a_more_request_is_still_a_follow_up(client, db, message):
    seed_library(db, make_user(db), n=12)
    games = _catalog(db)
    first, _ = await _send(client, db, "Gift ideas on PC, I want more RPGs, top 3", provider_games=games)
    history = _turns(("Gift ideas on PC, I want more RPGs, top 3", first["response"]))
    body, fake = await _send(client, db, message, history=history, provider_games=games)
    assert fake.calls == []
    assert _names(body["response"])


async def test_you_are_right_about_a_game_still_goes_to_the_model(client, db):
    seed_library(db, make_user(db), n=12)
    games = _catalog(db)
    first, _ = await _send(client, db, "Gift ideas on PC, I want more RPGs, top 3", provider_games=games)
    history = _turns(("Gift ideas on PC, I want more RPGs, top 3", first["response"]))
    fake = FakeOllama("Model answer.")
    with _provider(games):
        response = await ask(client, "you're right about Hades", fake, history=history)
    assert len(fake.calls) == 1
    assert response.json()["response"]


# ── Privacy and the learning switch ────────────────────────────────────────

async def test_with_learning_on_the_question_turn_is_kept_and_chat_data_delete_removes_it(client, db):
    user = make_user(db)
    seed_library(db, user, n=12)
    from models import ChatTurn
    from services import chat_learning
    await _send(client, db, GIFT_QUESTION)
    assert db.query(ChatTurn).count() == 1
    chat_learning.delete_all(db, user)
    assert db.query(ChatTurn).count() == 0


async def test_with_learning_off_nothing_is_kept_and_the_question_is_the_same(client, db):
    user = make_user(db)
    seed_library(db, user, n=12)
    from models import ChatTurn
    from services import chat_learning
    chat_learning.set_enabled(db, user, False)
    body, _ = await _send(client, db, GIFT_QUESTION)
    assert ASKING in body["response"]
    assert db.query(ChatTurn).count() == 0


async def test_the_question_is_not_a_pick_delivery(client, db):
    seed_library(db, make_user(db), n=12)
    from models import RecommendationDelivered
    await _send(client, db, GIFT_QUESTION)
    assert db.query(RecommendationDelivered).count() == 0


async def test_asking_logs_counts_only_never_text(client, db, caplog):
    seed_library(db, make_user(db), n=12)
    import logging
    with caplog.at_level(logging.INFO):
        await _send(client, db, GIFT_QUESTION)
    lines = [r.getMessage() for r in caplog.records if "chat_questions" in r.getMessage()]
    assert lines and all("platform" not in l.lower() and "which" not in l.lower() for l in lines), lines
    assert any("asked=1" in l for l in lines)


async def test_chip_labels_are_plain_text_from_the_library(client, db):
    user = make_user(db)
    game = make_game(db, steam_appid=8100, name="Odd Game", genres=["<script>alert(1)</script>"])
    make_user_game(db, user, game, playtime_minutes=600, status="played")
    body, _ = await _send(client, db, GIFT_QUESTION)
    for chip in body["chips"]:
        assert "<" not in chip["label"] and "<" not in chip["message"], chip
