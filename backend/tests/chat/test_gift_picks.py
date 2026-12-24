"""Gift, buy and "something new" questions (specs/grounded-chat-picks.md).

The failures these tests come from: a player asked for the top 5 games to be
gifted, got 3; a "you're right" follow-up repeated the same three; a game the
player owns with 90 hours was suggested; a game outside the library was
suggested without saying so; the reasons were generic and named one game each.

The picks are chosen and explained by the backend from the player's own rows,
so the model can neither miscount, repeat, nor suggest an owned game. The
model is never called for these questions, and each test says so.
"""
import re
from unittest.mock import patch

import pytest

from tests.chat.support import PLAY_ASKED, ALREADY_SAID, FakeOllama, ask, seed_library
from tests.conftest import make_game, make_user

pytestmark = pytest.mark.asyncio

GENERIC_FILLER = (
    "might appreciate", "might enjoy", "you might like", "immersive experiences",
    "testament", "keep in mind that these are just suggestions",
)
CATALOG_NAMES = [
    "Ember Courier", "Moss Cathedral", "Tidal Foundry", "Paper Lighthouse", "Cinder Orchard",
    "Hollow Regatta", "Salt Observatory", "Brass Meridian",
]
GIFT_QUESTION = "If one person would gift me a game, what are the top 5 games you would recommend?"


def _catalog(db, genres=None, names=CATALOG_NAMES):
    """Games that exist in the catalog but are not in the player's library."""
    genres = genres or ["Role-playing (RPG)", "Adventure", "Action", "Strategy"]
    from models import Game
    games = []
    for i, name in enumerate(names):
        game = db.query(Game).filter(Game.name == name).first()
        games.append(game or make_game(db, steam_appid=7000 + i, name=name, genres=[genres[i % len(genres)]]))
    return games


def _played_genres(truth):
    """Genres the seeded player has hours in, most hours first."""
    minutes: dict[str, int] = {}
    for g in truth.games:
        for genre in g["genres"]:
            minutes[genre] = minutes.get(genre, 0) + g["minutes"]
    return [genre for genre, m in sorted(minutes.items(), key=lambda kv: -kv[1]) if m > 0]


def _names(text: str) -> list[str]:
    return [p.split(" (not in your library)")[0] for p in _picks(text)]


def _provider(games):
    """What the Discover recommender would return, best first."""
    rows = [{"game_id": g.id, "name": g.name} for g in games]
    return patch("services.chat_picks.discover_candidates",
                 side_effect=lambda user, db, n, exclude=frozenset(): [r for r in rows if r["game_id"] not in exclude][:n])


def _picks(text: str) -> list[str]:
    return re.findall(r"^\s*\d+\.\s+(.+)$", text, flags=re.MULTILINE)


def _genre_hours(truth, genre: str) -> str:
    minutes = sum(g["minutes"] for g in truth.games if genre in g["genres"])
    return f"{round(minutes / 60, 1)}h"


async def _gift(client, db, message=GIFT_QUESTION, *, provider_games=None, history=None):
    fake = FakeOllama("MODEL SHOULD NOT BE USED")
    with _provider(provider_games if provider_games is not None else _catalog(db)):
        response = await ask(client, message, fake, history=ALREADY_SAID if history is None else history)
    assert response.status_code == 200
    return response.json(), fake


async def test_the_count_asked_for_is_the_count_given(client, db):
    seed_library(db, make_user(db), n=12)
    body, fake = await _gift(client, db)
    assert len(_picks(body["response"])) == 5
    assert fake.calls == []


@pytest.mark.parametrize("count,word", [(3, "3"), (4, "four"), (2, "two")])
async def test_other_counts_are_honoured(client, db, count, word):
    seed_library(db, make_user(db), n=12)
    body, _ = await _gift(client, db, f"Gift ideas for me: give me {word} games to ask for")
    assert len(_picks(body["response"])) == count


async def test_a_game_the_player_owns_is_never_suggested(client, db):
    user = make_user(db)
    truth = seed_library(db, user, n=12)
    owned_played = next(g["name"] for g in truth.games if g["status"] == "played")
    owned = next(g for g in truth.games if g["name"] == owned_played)
    from models import Game
    owned_game = db.query(Game).filter(Game.name == owned_played).one()
    # The recommender returns the owned, played game first; the chat must drop it.
    games = [owned_game] + _catalog(db)
    body, _ = await _gift(client, db, provider_games=games)
    text = body["response"]
    assert owned["name"] not in _names(text)
    assert len(_picks(text)) == 5


async def test_every_pick_says_it_is_not_in_the_library(client, db):
    seed_library(db, make_user(db), n=12)
    body, _ = await _gift(client, db)
    for pick in _picks(body["response"]):
        assert "not in your library" in pick.lower()


async def test_each_reason_cites_real_library_facts(client, db):
    user = make_user(db)
    truth = seed_library(db, user, n=12)
    catalog = _catalog(db, genres=_played_genres(truth))
    body, _ = await _gift(client, db, provider_games=catalog)
    picks = _picks(body["response"])
    assert len(picks) == 5
    for game, pick in zip(catalog, picks):
        genre = game.genres[0]
        assert game.name in pick
        assert genre in pick
        assert _genre_hours(truth, genre) in pick, pick
    text = body["response"].lower()
    assert not any(phrase in text for phrase in GENERIC_FILLER)


async def test_the_answer_names_the_closest_owned_game_with_its_real_hours(client, db):
    user = make_user(db)
    truth = seed_library(db, user, n=12)
    catalog = _catalog(db, genres=_played_genres(truth))
    body, _ = await _gift(client, db, provider_games=catalog)
    first = _picks(body["response"])[0]
    genre = catalog[0].genres[0]
    same_genre = [g for g in truth.games if genre in g["genres"] and g["minutes"] > 0]
    closest = max(same_genre, key=lambda g: g["minutes"])
    assert closest["name"] in first and truth.hours(closest) in first


async def test_fewer_games_than_asked_is_said_plainly_and_never_padded(client, db):
    seed_library(db, make_user(db), n=12)
    body, _ = await _gift(client, db, provider_games=_catalog(db, names=CATALOG_NAMES[:3]))
    text = body["response"]
    assert len(_picks(text)) == 3
    assert re.search(r"only (found )?(3|three)", text, flags=re.IGNORECASE)


async def test_nothing_to_suggest_is_said_and_the_model_stays_out(client, db):
    seed_library(db, make_user(db), n=12)
    body, fake = await _gift(client, db, provider_games=[])
    assert _picks(body["response"]) == []
    assert "no games" in body["response"].lower() or "nothing" in body["response"].lower()
    assert fake.calls == []


async def test_a_follow_up_never_repeats_a_game_named_before(client, db):
    seed_library(db, make_user(db), n=12)
    catalog = _catalog(db)
    first, _ = await _gift(client, db, provider_games=catalog)
    shown = _names(first["response"])
    history = [
        {"role": "user", "content": GIFT_QUESTION},
        {"role": "assistant", "content": first["response"]},
    ]
    second, fake = await _gift(client, db, "give me 3 more", provider_games=catalog, history=history)
    again = _names(second["response"])
    assert len(again) == 3
    assert not set(shown) & set(again)
    assert fake.calls == []


async def test_you_are_right_after_a_short_list_completes_it_without_repeats(client, db):
    seed_library(db, make_user(db), n=12)
    catalog = _catalog(db)
    history = [
        {"role": "user", "content": GIFT_QUESTION},
        {"role": "assistant", "content": f"1. {catalog[0].name} (not in your library): x\n2. {catalog[1].name} (not in your library): y\n3. {catalog[2].name} (not in your library): z"},
    ]
    body, _ = await _gift(client, db, "i asked 5, you shared 3", provider_games=catalog, history=history)
    names = _names(body["response"])
    assert len(names) == 5 and len(set(names)) == 5
    assert names[:3] == [g.name for g in catalog[:3]]  # the three already given stay


async def test_a_question_about_the_players_own_backlog_still_uses_the_backlog_path(client, db):
    seed_library(db, make_user(db), n=12)
    fake = FakeOllama("ok")
    with _provider(_catalog(db)) as provider:
        await ask(client, "Which games should I play next?", fake, history=PLAY_ASKED)
    assert provider.call_count == 0
    assert "Games you could pick next" in fake.last_user_content


# ── Review fixes ───────────────────────────────────────────────────────────

OWNER_FIRST_MESSAGE = (
    "how do you see my game profile? if one person would gift me a game, "
    "what is the top 5 games you would recommend/suggest?"
)


async def test_a_profile_and_a_gift_question_in_one_message_are_both_answered(client, db):
    seed_library(db, make_user(db), n=24)
    body, fake = await _gift(client, db, OWNER_FIRST_MESSAGE)
    text = body["response"]
    assert "You own 24 games" in text
    assert len(_picks(text)) == 5
    assert text.index("You own 24 games") < text.index("1. ")
    assert fake.calls == []


async def test_a_count_above_the_cap_says_why_it_is_shorter(client, db):
    seed_library(db, make_user(db), n=12)
    names = [f"Catalog Title {chr(65 + i)}" for i in range(14)]
    body, _ = await _gift(client, db, "top 15 games to gift me", provider_games=_catalog(db, names=names))
    text = body["response"]
    assert len(_picks(text)) == 10
    assert "at most 10" in text


async def test_i_already_own_it_refreshes_the_list_without_the_model(client, db):
    user = make_user(db)
    truth = seed_library(db, user, n=12)
    catalog = _catalog(db)
    history = [
        {"role": "user", "content": GIFT_QUESTION},
        {"role": "assistant", "content": "\n".join(f"{i}. {g.name} (not in your library): x" for i, g in enumerate(catalog[:5], 1))},
    ]
    owned = catalog[1].name
    from models import UserGame
    db.add(UserGame(user_id=user.id, game_id=catalog[1].id, status="played", playtime_minutes=5430))
    db.commit()
    body, fake = await _gift(client, db, f"i already have and played {owned.lower()}", provider_games=catalog, history=history)
    names = _names(body["response"])
    assert owned not in names
    assert len(names) == 5
    assert names[:1] == [catalog[0].name]
    assert fake.calls == []


async def test_games_in_earlier_model_written_lists_are_not_repeated(client, db):
    seed_library(db, make_user(db), n=12)
    catalog = _catalog(db)
    history = [
        {"role": "user", "content": GIFT_QUESTION},
        {"role": "assistant", "content": f"{catalog[0].name} - a great pick.\n{catalog[1].name} - another one.\n{catalog[2].name} - and one more."},
    ]
    body, _ = await _gift(client, db, "i asked 5, you shared 3", provider_games=catalog, history=history)
    names = _names(body["response"])
    assert len(names) == 5
    assert not {catalog[0].name, catalog[1].name, catalog[2].name} & set(names)


async def test_a_kept_name_that_is_now_owned_or_unknown_is_not_kept(client, db):
    user = make_user(db)
    seed_library(db, user, n=12)
    catalog = _catalog(db)
    history = [
        {"role": "user", "content": GIFT_QUESTION},
        {"role": "assistant", "content": f"1. {catalog[0].name} (not in your library): x\n2. Invented Title (not in your library): y"},
    ]
    body, _ = await _gift(client, db, "you're right", provider_games=catalog, history=history)
    names = _names(body["response"])
    assert "Invented Title" not in names
    assert len(names) == 5


@pytest.mark.parametrize("message", [
    "what present for my birthday should I ask for? top 5",
    "top 5 games to ask for at Christmas",
])
async def test_more_gift_phrasings_are_recognised(client, db, message):
    seed_library(db, make_user(db), n=12)
    body, fake = await _gift(client, db, message)
    assert len(_picks(body["response"])) == 5
    assert fake.calls == []


async def test_a_picks_answer_is_stored_only_while_learning_is_on_and_deleted_with_chat_data(client, db):
    from models import ChatTurn, User
    from services import chat_data_cli, chat_learning
    user = make_user(db)
    seed_library(db, user, n=12)
    body, _ = await _gift(client, db)
    assert body["turn_id"] is not None
    turn = db.query(ChatTurn).one()
    assert turn.source == "direct"
    code, _ = chat_data_cli.run(["delete", "--yes"], db)
    assert code == 0 and db.query(ChatTurn).count() == 0
    chat_learning.set_enabled(db, db.query(User).first(), False)
    body, _ = await _gift(client, db)
    assert body["turn_id"] is None and db.query(ChatTurn).count() == 0


# ── Re-review fixes ────────────────────────────────────────────────────────

def _gift_thread(catalog):
    return [
        {"role": "user", "content": GIFT_QUESTION},
        {"role": "assistant", "content": "\n".join(f"{i}. {g.name} (not in your library): x" for i, g in enumerate(catalog[:5], 1))},
    ]


@pytest.mark.parametrize("message", [
    "tell me more about my backlog",
    "I have 3 hours a week, which of my games is shortest?",
    "which of my games have I played the most hours in?",
])
async def test_a_later_unrelated_message_in_a_gift_thread_is_not_a_follow_up(client, db, message):
    seed_library(db, make_user(db), n=12)
    catalog = _catalog(db)
    fake = FakeOllama("model answer")
    with _provider(catalog):
        response = await ask(client, message, fake, history=_gift_thread(catalog))
    assert "not in your library" not in response.json()["response"]


@pytest.mark.parametrize("message", ["what did I play on my birthday", "which game did I start at christmas?"])
async def test_a_birthday_or_christmas_alone_is_not_a_gift_request(client, db, message):
    seed_library(db, make_user(db), n=12)
    fake = FakeOllama("model answer")
    with _provider(_catalog(db)):
        response = await ask(client, message, fake)
    assert "not in your library" not in response.json()["response"]


async def test_a_profile_and_gift_message_that_names_genres_still_answers_the_gift_part(client, db):
    seed_library(db, make_user(db), n=24)
    message = "describe my game profile by genres and hours, and what are the top 5 games to gift me?"
    body, fake = await _gift(client, db, message)
    assert "You own 24 games" in body["response"]
    assert len(_picks(body["response"])) == 5
    assert fake.calls == []


async def test_a_kept_name_that_became_owned_is_replaced(client, db):
    user = make_user(db)
    seed_library(db, user, n=12)
    catalog = _catalog(db)
    from models import UserGame
    db.add(UserGame(user_id=user.id, game_id=catalog[0].id, status="played", playtime_minutes=600))
    db.commit()
    history = [
        {"role": "user", "content": GIFT_QUESTION},
        {"role": "assistant", "content": f"1. {catalog[0].name} (not in your library): x\n2. {catalog[1].name} (not in your library): y"},
    ]
    body, _ = await _gift(client, db, "you're right", provider_games=catalog, history=history)
    names = _names(body["response"])
    assert catalog[0].name not in names and len(names) == 5
    assert catalog[1].name in names
