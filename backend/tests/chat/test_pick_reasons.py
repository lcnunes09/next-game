"""A chat pick says why the ranker chose it (specs/grounded-chat-picks.md, Phase 1 and the requirement on reasons).

The reason used to be rebuilt in the chat from genre hours, so it could name a
game the ranker never compared. It now cites the ranker's own closest library
game and its match strength, and falls back to the genre sentence only when the
ranker gave no explanation. The model is never called.
"""
from unittest.mock import patch

import pytest

from models import RecommendationDelivered, UserGame
from tests.chat.support import seed_library
from tests.chat.test_gift_picks import _catalog, _gift, _names
from tests.conftest import make_user

pytestmark = pytest.mark.asyncio


def _owned(db, user, rank_from_top):
    """The library game with the `rank_from_top`-th most hours (0 = most played)."""
    rows = sorted(db.query(UserGame).filter(UserGame.user_id == user.id).all(),
                  key=lambda ug: -(ug.playtime_minutes or 0))
    return rows[rank_from_top]


def _reasons(text):
    return {line.split(" (not in your library)")[0].split(". ", 1)[1]: line for line in text.splitlines()
            if " (not in your library)" in line}


def _explainer(seed_game_id, comparison="strong", strength=78.0):
    from services.chat_picks import RankerReason
    return patch("services.chat_picks.ranker_reason",
                 side_effect=lambda user, db, game, *shared: RankerReason(seed_game_id, comparison, strength))


async def test_the_reason_cites_the_rankers_closest_game_not_the_most_played_in_the_genre(client, db):
    user = make_user(db)
    seed_library(db, user, n=12)
    third = _owned(db, user, 2)
    most = _owned(db, user, 0)
    with _explainer(third.game_id):
        body, fake = await _gift(client, db, provider_games=_catalog(db))
    text = body["response"]
    assert third.game.name in text
    assert f"{round(third.playtime_minutes / 60, 1)}h" in text
    assert f"closest being {most.game.name}" not in text
    assert fake.calls == []


async def test_the_reason_shows_the_match_strength(client, db):
    seed_library(db, make_user(db), n=12)
    with _explainer(None, comparison=None, strength=78.0):
        body, _ = await _gift(client, db, provider_games=_catalog(db))
    assert "Strength 78%" in body["response"]
    assert "match strength" not in body["response"].lower()


async def test_a_weak_comparison_is_called_a_loose_match(client, db):
    user = make_user(db)
    seed_library(db, user, n=12)
    with _explainer(_owned(db, user, 1).game_id, comparison="weak"):
        body, _ = await _gift(client, db, provider_games=_catalog(db))
    assert "loose match" in body["response"]


async def test_without_a_ranker_explanation_the_genre_sentence_is_kept(client, db):
    seed_library(db, make_user(db), n=12)
    with patch("services.chat_picks.ranker_reason", return_value=None):
        body, _ = await _gift(client, db, provider_games=_catalog(db))
    assert "you have" in body["response"] and "closest being" in body["response"]


async def test_a_failing_explainer_never_breaks_the_answer(client, db):
    seed_library(db, make_user(db), n=12)
    with patch("services.chat_picks.ranker_reason", side_effect=RuntimeError("boom")):
        body, _ = await _gift(client, db, provider_games=_catalog(db))
    assert len(_names(body["response"])) == 5


async def test_the_real_explainer_uses_the_discover_comparison(client, db):
    """No stub of ranker_reason: the seed comes from the same most-similar
    lookup the Discover explanation uses."""
    user = make_user(db)
    seed_library(db, user, n=12)
    seed = _owned(db, user, 3)
    with patch("recommender.hybrid.most_similar_seed_games_blended", return_value=[(seed.game_id, 0.9)]):
        body, _ = await _gift(client, db, provider_games=_catalog(db))
    assert seed.game.name in body["response"]


async def test_a_strong_comparison_says_closest_to(client, db):
    user = make_user(db)
    seed_library(db, user, n=12)
    seed = _owned(db, user, 1)
    with _explainer(seed.game_id, comparison="strong"):
        body, _ = await _gift(client, db, provider_games=_catalog(db))
    assert f"closest to your {seed.game.name}" in body["response"]
    assert "loose match" not in body["response"]


async def test_an_ungrounded_comparison_claims_no_closeness(client, db):
    """No theme data on either game: the ranker could not compare, so the reason
    must not say "closest to"; the strength is still shown."""
    user = make_user(db)
    seed_library(db, user, n=12)
    with _explainer(_owned(db, user, 1).game_id, comparison="ungrounded", strength=64.0):
        body, _ = await _gift(client, db, provider_games=_catalog(db))
    assert "closest to your" not in body["response"] and "loose match" not in body["response"]
    assert "Strength 64%" in body["response"]


async def test_a_database_error_in_one_explanation_does_not_cost_the_others(client, db):
    from sqlalchemy import text
    from sqlalchemy.orm import Session
    from services.chat_picks import RankerReason
    user = make_user(db)
    seed_library(db, user, n=12)
    seed = _owned(db, user, 1)
    calls = []

    def flaky(user_, db_, game, *shared):
        calls.append(game.id)
        if len(calls) == 1:
            db_.execute(text("select * from table_that_does_not_exist"))
        return RankerReason(seed.game_id, "strong", 70.0)

    with patch("services.chat_picks.ranker_reason", side_effect=flaky), \
            patch.object(Session, "rollback", autospec=True, side_effect=Session.rollback) as rollback:
        body, _ = await _gift(client, db, provider_games=_catalog(db))
    assert rollback.called
    assert body["response"].count(f"closest to your {seed.game.name}") == 4


async def test_the_strength_shown_is_stored_on_the_chat_delivery(client, db):
    """Calibration compares outcomes with the strength the player saw."""
    user = make_user(db)
    seed_library(db, user, n=12)
    with _explainer(None, comparison=None, strength=78.0):
        await _gift(client, db, provider_games=_catalog(db))
    db.expire_all()
    rows = db.query(RecommendationDelivered).filter_by(user_id=user.id, context="chat").all()
    assert len(rows) == 5 and all(r.strength_score == pytest.approx(78.0) for r in rows)


async def test_a_pick_without_a_ranker_strength_is_delivered_with_none(client, db):
    user = make_user(db)
    seed_library(db, user, n=12)
    with patch("services.chat_picks.ranker_reason", return_value=None):
        await _gift(client, db, provider_games=_catalog(db))
    db.expire_all()
    rows = db.query(RecommendationDelivered).filter_by(user_id=user.id, context="chat").all()
    assert len(rows) == 5 and all(r.strength_score is None for r in rows)
