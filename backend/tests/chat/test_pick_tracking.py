"""Chat picks feed the same learning loop as Discover (specs/grounded-chat-picks.md, section 6).

The gap this closes: a game shown by the chat was never recorded as a delivery,
so a game bought or played afterwards did not count as a good recommendation,
and "I already have it" or "not interested" said in the chat was forgotten.
The model is never called for these answers, and each test says so.
"""
from datetime import timedelta

import pytest

from models import Game, RecommendationDelivered, RecommendationFeedback, RecommendationOutcome, UserGame
from tests.chat.support import FakeOllama, ask, seed_library
from tests.chat.test_gift_picks import GIFT_QUESTION, _catalog, _gift, _names, _provider
from tests.conftest import make_user

pytestmark = pytest.mark.asyncio


def _chat_rows(db, user):
    db.expire_all()
    return (db.query(RecommendationDelivered)
            .filter(RecommendationDelivered.user_id == user.id, RecommendationDelivered.context == "chat")
            .order_by(RecommendationDelivered.id).all())


def _dismissals(db, user):
    db.expire_all()
    return (db.query(RecommendationFeedback)
            .filter(RecommendationFeedback.user_id == user.id, RecommendationFeedback.feedback_type == "dismiss",
                    RecommendationFeedback.removed_at.is_(None)).all())


def _history(body, question=GIFT_QUESTION):
    return [{"role": "user", "content": question}, {"role": "assistant", "content": body["response"]}]


async def test_every_listed_pick_is_recorded_as_a_chat_delivery_in_order(client, db):
    user = make_user(db)
    seed_library(db, user, n=12)
    body, fake = await _gift(client, db, provider_games=_catalog(db))
    names = _names(body["response"])
    rows = _chat_rows(db, user)
    assert [db.get(Game, r.game_id).name for r in rows] == names
    assert [r.rank_position for r in rows] == list(range(1, len(names) + 1))
    assert len({r.recommendation_batch_id for r in rows}) == 1
    assert fake.calls == []


async def test_a_question_that_is_not_a_pick_request_records_nothing(client, db):
    user = make_user(db)
    seed_library(db, user, n=12)
    with _provider(_catalog(db)):
        await ask(client, "How many games do I own?", FakeOllama("ok"))
    assert _chat_rows(db, user) == []


async def test_completing_a_short_list_records_only_the_new_picks(client, db):
    user = make_user(db)
    seed_library(db, user, n=12)
    catalog = _catalog(db)
    first, _ = await _gift(client, db, provider_games=catalog[:3])
    assert len(_names(first["response"])) == 3
    await _gift(client, db, "i asked 5, you shared 3", provider_games=catalog, history=_history(first))
    game_ids = [r.game_id for r in _chat_rows(db, user)]
    assert len(game_ids) == 5
    assert len(set(game_ids)) == 5, "a kept pick must not be delivered a second time"


async def test_a_recording_failure_never_breaks_the_answer(client, db):
    seed_library(db, make_user(db), n=12)
    from unittest.mock import patch
    with patch("services.chat_pick_tracking.record_chat_deliveries", side_effect=RuntimeError("db down")):
        body, _ = await _gift(client, db, provider_games=_catalog(db))
    assert len(_names(body["response"])) == 5


async def test_a_chat_delivery_is_measured_like_any_other_delivery(client, db):
    """A pick that is played within a week counts as a good recommendation."""
    from services.outcome_tracking import measure_outcomes
    user = make_user(db)
    seed_library(db, user, n=12)
    catalog = _catalog(db)
    await _gift(client, db, provider_games=catalog)
    delivered = _chat_rows(db, user)[0]
    db.add(UserGame(user_id=user.id, game_id=delivered.game_id, status="playing", playtime_minutes=90,
                    last_played=delivered.delivered_at + timedelta(days=1)))
    db.commit()
    measure_outcomes(db, now=delivered.delivered_at + timedelta(days=8), user_id=user.id)
    outcome = db.query(RecommendationOutcome).filter(RecommendationOutcome.delivered_id == delivered.id).one()
    assert outcome.played_within_7d is True


async def test_chat_deliveries_do_not_change_the_discover_rotation(client, db):
    """Discover rotates games it showed repeatedly; chat rows have their own
    context, so asking the chat must not push games down in the Discover tab."""
    from recommender.hybrid import _repeat_delivery_penalties
    user = make_user(db)
    seed_library(db, user, n=12)
    before = _repeat_delivery_penalties(user.id, db)
    await _gift(client, db, provider_games=_catalog(db))
    assert _repeat_delivery_penalties(user.id, db) == before


# ── Feedback said in the chat ──────────────────────────────────────────────

async def _first_list(client, db, user):
    seed_library(db, user, n=12)
    catalog = _catalog(db)
    body, _ = await _gift(client, db, provider_games=catalog)
    return catalog, body


async def test_i_already_have_a_pick_is_stored_as_dismiss_and_the_list_is_refilled(client, db):
    user = make_user(db)
    catalog, first = await _first_list(client, db, user)
    picked = _names(first["response"])
    target = picked[1]
    body, fake = await _gift(client, db, f"i already have {target}", provider_games=catalog, history=_history(first))
    names = _names(body["response"])
    assert target not in names and len(names) == 5
    assert [db.get(Game, f.game_id).name for f in _dismissals(db, user)] == [target]
    assert fake.calls == []


async def test_not_interested_in_a_pick_is_stored_as_dismiss(client, db):
    user = make_user(db)
    catalog, first = await _first_list(client, db, user)
    target = _names(first["response"])[0]
    body, _ = await _gift(client, db, f"not interested in {target}", provider_games=catalog, history=_history(first))
    assert target not in _names(body["response"])
    assert [db.get(Game, f.game_id).name for f in _dismissals(db, user)] == [target]


async def test_saying_it_twice_keeps_one_dismissal_and_restores_a_removed_one(client, db):
    user = make_user(db)
    catalog, first = await _first_list(client, db, user)
    target = _names(first["response"])[0]
    history = _history(first)
    await _gift(client, db, f"not interested in {target}", provider_games=catalog, history=history)
    await _gift(client, db, f"not interested in {target}", provider_games=catalog, history=history)
    assert len(_dismissals(db, user)) == 1
    from datetime import datetime, timezone
    row = db.query(RecommendationFeedback).filter_by(user_id=user.id).one()
    row.removed_at = datetime.now(timezone.utc)
    db.commit()
    await _gift(client, db, f"i already have {target}", provider_games=catalog, history=history)
    assert len(_dismissals(db, user)) == 1


async def test_a_sentence_that_names_no_pick_stores_no_feedback(client, db):
    user = make_user(db)
    catalog, first = await _first_list(client, db, user)
    with _provider(catalog):
        await ask(client, "i have 3 hours a week", FakeOllama("ok"), history=_history(first))
    assert _dismissals(db, user) == []


async def test_naming_a_game_the_player_owns_stores_no_dismissal(client, db):
    """An owned game is already excluded; there is nothing to learn from it."""
    user = make_user(db)
    catalog, first = await _first_list(client, db, user)
    owned = db.query(UserGame).filter(UserGame.user_id == user.id).first().game.name
    await _gift(client, db, f"i already have {owned}", provider_games=catalog, history=_history(first))
    assert _dismissals(db, user) == []
