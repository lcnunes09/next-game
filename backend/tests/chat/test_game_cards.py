"""An answer that names library games carries those games as data, so the page
can show cards (specs/chat-visible-grounding.md, phase 4)."""
import pytest

pytestmark = pytest.mark.asyncio

from tests.chat.support import FakeOllama, ask, game_name, seed_library
from tests.conftest import make_user



async def test_games_named_in_the_answer_come_back_as_cards(client, db):
    truth = seed_library(db, make_user(db), n=12)
    named = truth.most_played["name"]
    response = await ask(client, "Tell me about my most played game, and why you like it?", FakeOllama(f"{named} is your most played."))
    games = response.json()["games"]
    assert [g["name"] for g in games] == [named]
    assert games[0]["status"] == truth.most_played["status"]
    assert games[0]["hours"] == round(truth.most_played["minutes"] / 60, 1)


async def test_at_most_five_cards(client, db):
    truth = seed_library(db, make_user(db), n=12)
    names = ", ".join(g["name"] for g in truth.games[:8])
    response = await ask(client, "Tell me about my games, and why you like them?", FakeOllama(f"{names}."))
    assert len(response.json()["games"]) <= 5


async def test_a_game_the_answer_does_not_name_has_no_card(client, db):
    seed_library(db, make_user(db), n=12)
    response = await ask(client, "Tell me a fun fact about my library, and why?", FakeOllama("Libraries are great."))
    assert response.json()["games"] == []


async def test_a_direct_answer_lists_its_games_too(client, db):
    truth = seed_library(db, make_user(db), n=12)
    response = await ask(client, "What is my most played game?", FakeOllama("unused"))
    assert truth.most_played["name"] in [g["name"] for g in response.json()["games"]]


async def test_a_dropped_sentence_does_not_leave_its_game_as_a_card(client, db):
    truth = seed_library(db, make_user(db), n=12)
    named = truth.most_played["name"]
    response = await ask(client, "Tell me about my most played game, and why?", FakeOllama(f"{named} has 7777 hours."))
    assert named not in response.json()["response"] or response.json()["source"] != "model"
    shown = response.json()["response"]
    assert all(g["name"] in shown for g in response.json()["games"])


# ── matching rules (review of the first version) ─────────────────────────────

def _library_sync(db, *specs):
    from tests.conftest import make_game, make_user_game
    user = make_user(db)
    for appid, name in specs:
        make_user_game(db, user, make_game(db, steam_appid=appid, name=name), playtime_minutes=60, status="played")
    return user


def _library(db, *specs):
    """A library holding exactly these (appid, name) games."""
    from tests.conftest import make_game, make_user_game
    user = make_user(db)
    for appid, name in specs:
        make_user_game(db, user, make_game(db, steam_appid=appid, name=name), playtime_minutes=60, status="played")
    return user


async def _cards(client, text):
    response = await ask(client, "Tell me something about my library, and why?", FakeOllama(text))
    return [g["name"] for g in response.json()["games"]]


async def test_portal_does_not_card_inside_portal_2(client, db):
    _library(db, (1, "Portal"), (2, "Portal 2"))
    assert await _cards(client, "Portal 2 is a favourite.") == ["Portal 2"]
    assert sorted(await _cards(client, "Portal and Portal 2 are both here.")) == ["Portal", "Portal 2"]


async def test_an_unowned_sequel_does_not_card_the_owned_base_game(client, db):
    _library(db, (1, "Hades"), (3, "Half-Life 2"))
    assert await _cards(client, "Hades II is not in your library.") == []
    assert await _cards(client, "Half-Life 2: Episode One is not in your library.") == []
    assert await _cards(client, "You have played Hades before.") == ["Hades"]
    assert await _cards(client, "Half-Life 2: a classic.") == ["Half-Life 2"]


async def test_common_word_titles_need_the_exact_case_and_not_a_sentence_start(client, db):
    _library(db, (1, "Control"), (2, "It"), (3, "Inside"))
    assert await _cards(client, "You have control over what to play, and it is inside your backlog.") == []
    assert await _cards(client, "It is a short answer. Inside is open.") == []
    assert await _cards(client, "You finished Control last week.") == ["Control"]
    assert await _cards(client, 'Try "Inside" next.') == ["Inside"]


async def test_a_hidden_game_never_gets_a_card(client, db):
    from tests.conftest import make_game, make_user_game
    user = _library(db, (1, "Hades"))
    make_user_game(db, user, make_game(db, steam_appid=9, name="Secret Quest"), hidden=True)
    assert await _cards(client, "Hades and Secret Quest.") == ["Hades"]


async def test_a_removed_sentence_leaves_no_card(client, db):
    # The invented hours are not in the facts, so that sentence is dropped; the
    # card must come from what the player sees, not from what the model wrote.
    truth = seed_library(db, make_user(db), n=12)
    named = truth.most_played["name"]
    other = next(g["name"] for g in truth.games if g["name"] != named)
    fake = FakeOllama(f"{named} has 7777 hours. {other} is in your library.")
    response = await ask(client, "Tell me about my most played game, and why?", fake)
    body = response.json()
    assert body["source"] == "model_checked"
    assert named not in body["response"]
    assert named not in [g["name"] for g in body["games"]]


def test_a_common_word_title_leading_a_list_line_keeps_its_card(db):
    from services.chat_grounding import games_named_in, load_library_snapshot
    user = _library_sync(db, (1, "Control"), (2, "Inside"))
    rows = load_library_snapshot(user, db)
    text = "- Control: 12.5h (playing)\n- Inside: 3h (played)"
    assert sorted(ug.game.name for ug in games_named_in(text, rows)) == ["Control", "Inside"]
    # still no card for the plain word opening a sentence
    assert games_named_in("Control is a feeling.", rows) == []


def test_the_apps_own_list_lines_keep_their_cards(db):
    # Called directly: the model's own figures would be checked and removed,
    # but the app's fact lines are shown as they are.
    from services.chat_grounding import games_named_in, load_library_snapshot
    user = _library_sync(db, (1, "Hades"), (2, "Portal"))
    rows = load_library_snapshot(user, db)
    for line, name in [
        ("- Hades: 12.5h (played)", "Hades"), ("- Hades: 9/10 (played)", "Hades"),
        ("- Portal: last played 2026-12-01, 3h", "Portal"), ("Hades 9/10 is the best.", "Hades"),
        ("Hades 12.5 hours in total.", "Hades"), ("Hades 12 hours in total.", "Hades"),
    ]:
        assert [ug.game.name for ug in games_named_in(line, rows)] == [name], line


async def test_a_pronoun_after_a_title_is_not_a_roman_numeral(client, db):
    _library(db, (1, "Hades"))
    assert await _cards(client, "Hades I think is great.") == ["Hades"]
    assert await _cards(client, "Hades II is not here.") == []
    assert await _cards(client, "Hades 2 is not here.") == []
