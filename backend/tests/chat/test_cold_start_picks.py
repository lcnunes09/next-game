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
from tests.chat.support import FakeOllama, ask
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
    response = await ask(client, message, fake, history=history)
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
        response = await ask(client, GIFT_QUESTION, fake)
    text = response.json()["response"]
    assert len(_names(text)) == 5
    assert re.search(r"only 2 games you have played", text)


async def test_a_library_with_enough_played_games_gets_no_cold_note(client, db):
    from tests.chat.support import seed_library
    seed_library(db, make_user(db), n=12)
    rows = [{"game_id": g.id, "name": g.name} for g in _catalog(db)]
    with patch("services.chat_picks.discover_candidates",
               side_effect=lambda u, d, n, exclude=frozenset(): [r for r in rows if r["game_id"] not in exclude][:n]):
        response = await ask(client, GIFT_QUESTION, FakeOllama("x"))
    assert "can't match" not in response.json()["response"] and "only " not in response.json()["response"].split("\n")[0]
