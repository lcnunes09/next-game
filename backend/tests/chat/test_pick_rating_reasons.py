"""Ratings the player gave appear in a pick's reason when there are any
(specs/grounded-chat-picks.md, "Ratings in reasons"). Nothing is said about
ratings that do not exist."""
from unittest.mock import patch

import pytest

from models import UserGame
from tests.chat.support import seed_library
from tests.chat.test_gift_picks import _catalog, _gift, _played_genres, _picks
from tests.chat.test_pick_reasons import _explainer, _owned
from tests.conftest import make_user

pytestmark = pytest.mark.asyncio


async def test_a_rated_closest_game_shows_the_players_rating(client, db):
    user = make_user(db)
    seed_library(db, user, n=12)
    seed = _owned(db, user, 2)
    seed.personal_rating = 9
    db.commit()
    with _explainer(seed.game_id):
        body, _ = await _gift(client, db, provider_games=_catalog(db))
    assert f"closest to your {seed.game.name} ({round(seed.playtime_minutes / 60, 1)}h, {seed.status}, you rated it 9/10)" in body["response"]


async def test_an_unrated_closest_game_claims_no_rating(client, db):
    user = make_user(db)
    seed_library(db, user, n=12)
    seed = _owned(db, user, 2)
    seed.personal_rating = None
    db.commit()
    with _explainer(seed.game_id):
        body, _ = await _gift(client, db, provider_games=_catalog(db))
    assert "you rated it" not in body["response"]


async def test_the_genre_sentence_says_how_many_games_the_player_rated_and_the_average(client, db):
    user = make_user(db)
    truth = seed_library(db, user, n=12)
    genre = _played_genres(truth)[0]
    catalog = _catalog(db, genres=[genre])
    mine = [ug for ug in db.query(UserGame).filter(UserGame.user_id == user.id).all() if genre in (ug.game.genres or [])]
    mine[0].personal_rating, mine[1].personal_rating = 8, 5
    for extra in mine[2:]:
        extra.personal_rating = None
    db.commit()
    ratings, total = [8, 5], len(mine)
    with patch("services.chat_picks.ranker_reason", return_value=None):
        body, _ = await _gift(client, db, provider_games=catalog)
    first = _picks(body["response"])[0]
    average = round(sum(ratings) / len(ratings), 1)
    assert f"you rated {len(ratings)} of {total}, averaging {average:g}/10" in first


async def test_a_genre_with_no_ratings_claims_none(client, db):
    user = make_user(db)
    truth = seed_library(db, user, n=12)
    db.query(UserGame).filter(UserGame.user_id == user.id).update({"personal_rating": None})
    db.commit()
    with patch("services.chat_picks.ranker_reason", return_value=None):
        body, _ = await _gift(client, db, provider_games=_catalog(db, genres=_played_genres(truth)))
    assert "you rated" not in body["response"]
