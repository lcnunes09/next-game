"""Picks for a library with no played games, or only one or two
(specs/grounded-chat-picks.md, "Cold start").

The ranker learns taste from played and rated games. With none it returns
nothing, and the chat used to say "I found no games ... to suggest", which
was untrue: the catalog is full of well-rated games. The cold-start path
suggests well-rated games, prefers genres the player already owns, and says
plainly that it cannot match taste yet.
"""
import re
from unittest.mock import patch

import pytest

from models import RecommendationDelivered
from tests.chat.support import ALREADY_SAID, FakeOllama, ask
from tests.chat.test_gift_picks import GIFT_QUESTION, _catalog, _names, _picks
from tests.conftest import make_game, make_user, make_user_game

pytestmark = pytest.mark.asyncio


def _unplayed_library(db, user, n=4, genre="Role-playing (RPG)"):
    for i in range(n):
        game = make_game(db, steam_appid=9100 + i, name=f"Unopened {i}", genres=[genre])
        make_user_game(db, user, game, playtime_minutes=0, status="backlog")


def _rated_catalog(db):
    """Catalog games with distinct ratings; two are in the library's genre."""
    spec = [("Plain Action High", "Action", 95), ("Quiet RPG Mid", "Role-playing (RPG)", 80),
            ("Loud RPG Top", "Role-playing (RPG)", 90), ("Puzzle Low", "Puzzle", 70),
            ("Strategy Mid", "Strategy", 85), ("Shooter Mid", "Shooter", 82)]
    return [make_game(db, steam_appid=7200 + i, name=n, genres=[g], igdb_rating=r) for i, (n, g, r) in enumerate(spec)]


async def _ask(client, message=GIFT_QUESTION, history=None):
    fake = FakeOllama("MODEL SHOULD NOT BE USED")
    response = await ask(client, message, fake, history=ALREADY_SAID if history is None else history)
    assert response.status_code == 200 and fake.calls == []
    return response.json()["response"]


async def test_a_library_with_nothing_played_still_gets_picks_and_an_honest_note(client, db):
    user = make_user(db)
    _unplayed_library(db, user)
    _rated_catalog(db)
    text = await _ask(client)
    assert len(_names(text)) == 5
    assert "no games outside your library" not in text
    assert "haven't played" in text or "have not played" in text
    assert "match your taste" in text


async def test_cold_picks_prefer_the_players_genres_then_the_best_rated(client, db):
    user = make_user(db)
    _unplayed_library(db, user)
    _rated_catalog(db)
    names = _names(await _ask(client))
    assert names[:2] == ["Loud RPG Top", "Quiet RPG Mid"]  # library genre first, best rated first
    assert names[2] == "Plain Action High"  # then everything else by rating


async def test_cold_reasons_claim_no_taste_match_and_show_no_strength(client, db):
    user = make_user(db)
    _unplayed_library(db, user)
    _rated_catalog(db)
    text = await _ask(client)
    assert "Strength" not in text
    first = _picks(text)[0]
    assert "IGDB rating 90" in first
    assert "4 Role-playing (RPG) games" in first and "none played" in first


async def test_a_cold_pick_is_never_a_game_the_player_owns(client, db):
    user = make_user(db)
    _unplayed_library(db, user)
    owned = make_game(db, steam_appid=7300, name="Owned Masterpiece", genres=["Role-playing (RPG)"], igdb_rating=99)
    make_user_game(db, user, owned, playtime_minutes=0, status="backlog")
    _rated_catalog(db)
    assert "Owned Masterpiece" not in _names(await _ask(client))


async def test_cold_picks_are_not_delivered_to_the_learning_loop(client, db):
    """They are not ranker output, so outcomes measured from them would skew
    calibration (specs/grounded-chat-picks.md)."""
    user = make_user(db)
    _unplayed_library(db, user)
    _rated_catalog(db)
    await _ask(client)
    assert db.query(RecommendationDelivered).count() == 0


async def test_a_follow_up_in_a_cold_thread_gives_new_games_only(client, db):
    user = make_user(db)
    _unplayed_library(db, user)
    _rated_catalog(db)
    first = await _ask(client)
    history = [{"role": "user", "content": GIFT_QUESTION}, {"role": "assistant", "content": first}]
    more = await _ask(client, "give me 1 more", history)
    assert len(_names(more)) == 1 and not set(_names(more)) & set(_names(first))


async def test_two_played_games_use_the_ranker_with_a_thin_data_note(client, db):
    user = make_user(db)
    for i in range(2):
        game = make_game(db, steam_appid=9200 + i, name=f"Played {i}", genres=["Action"])
        make_user_game(db, user, game, playtime_minutes=600, status="played")
    catalog = _catalog(db)
    rows = [{"game_id": g.id, "name": g.name} for g in catalog]
    fake = FakeOllama("MODEL SHOULD NOT BE USED")
    with patch("services.chat_picks.discover_candidates",
               side_effect=lambda u, d, n, exclude=frozenset(): [r for r in rows if r["game_id"] not in exclude][:n]):
        response = await ask(client, GIFT_QUESTION, fake, history=ALREADY_SAID)
    text = response.json()["response"]
    assert len(_names(text)) == 5
    assert re.search(r"only 2 games you have played", text)


def _ranker_rows(db):
    return [{"game_id": g.id, "name": g.name} for g in _catalog(db)]


def _ranker():
    return lambda rows: patch("services.chat_picks.discover_candidates",
                              side_effect=lambda u, d, n, exclude=frozenset(): [r for r in rows if r["game_id"] not in exclude][:n])


def _played(db, user, count, minutes=600, start=9300, **kw):
    for i in range(count):
        game = make_game(db, steam_appid=start + i, name=f"Seed {start + i}", genres=["Action"])
        make_user_game(db, user, game, playtime_minutes=minutes, status="played", **kw)


COLD_NOTES = ("can't match your taste", "can't match it yet")
THIN_NOTE = "so these matches are rough"


async def test_two_played_games_get_the_thin_note_and_three_get_none(client, db):
    """The boundary of COLD_START_SEEDS: 2 seeds is thin, 3 is enough."""
    user = make_user(db)
    _played(db, user, 3)
    with _ranker()(_ranker_rows(db)):
        three = await _ask(client)
    assert THIN_NOTE not in three and not any(n in three for n in COLD_NOTES)
    db.query(__import__("models").UserGame).filter(
        __import__("models").UserGame.game.has(name="Seed 9300")).delete(synchronize_session=False)
    db.commit()
    with _ranker()(_ranker_rows(db)):
        two = await _ask(client)
    assert "only 2 games you have played" in two and THIN_NOTE in two


async def test_a_library_with_enough_played_games_gets_no_cold_note(client, db):
    from tests.chat.support import seed_library
    seed_library(db, make_user(db), n=12)
    with _ranker()(_ranker_rows(db)):
        text = await _ask(client)
    assert THIN_NOTE not in text and not any(n in text for n in COLD_NOTES) and "haven't played" not in text


async def test_an_empty_library_is_not_told_it_has_genres_or_games(client, db):
    make_user(db)
    _rated_catalog(db)
    text = await _ask(client)
    first = text.split("\n")[0]
    assert "library is empty" in first
    assert "genres you already own" not in text and "haven't played" not in text
    assert "None of its genres are in your library" not in text and "You own" not in text
    assert len(_names(text)) == 5


async def test_games_played_only_among_hidden_ones_do_not_claim_nothing_was_played(client, db):
    user = make_user(db)
    _unplayed_library(db, user)
    _played(db, user, 2, hidden=True)
    _rated_catalog(db)
    text = await _ask(client)
    assert "haven't played" not in text
    assert "hidden" in text.split("\n")[0] and "can't match your taste" in text.split("\n")[0]


async def test_a_game_marked_played_with_no_recorded_hours_is_not_called_unplayed(client, db):
    user = make_user(db)
    _played(db, user, 1, minutes=0)
    _rated_catalog(db)
    text = await _ask(client)
    assert "haven't played" not in text and "none played yet" not in text
    assert "play time" in text.split("\n")[0]


async def test_the_genre_clause_is_dropped_when_no_pick_matches_a_library_genre(client, db):
    user = make_user(db)
    _unplayed_library(db, user, genre="Racing")
    _rated_catalog(db)
    text = await _ask(client)
    assert "genres you already own" not in text
    assert "None of its genres are in your library" in _picks(text)[0]


async def test_one_game_of_a_genre_is_singular(client, db):
    user = make_user(db)
    _unplayed_library(db, user, n=1)
    _rated_catalog(db)
    text = await _ask(client)
    assert "You own 1 Role-playing (RPG) game, none played yet" in text and "1 Role-playing (RPG) games" not in text


async def test_cold_picks_never_show_the_players_ratings(client, db):
    user = make_user(db)
    for i in range(3):
        game = make_game(db, steam_appid=9500 + i, name=f"Rated Unplayed {i}", genres=["Role-playing (RPG)"])
        make_user_game(db, user, game, playtime_minutes=0, status="backlog", personal_rating=9)
    _rated_catalog(db)
    assert "you rated" not in (await _ask(client)).lower()
