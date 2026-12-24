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


# ── Learning switch, deletion, retries and loose wording ───────────────────

async def test_with_learning_off_nothing_is_recorded(client, db):
    user = make_user(db)
    catalog, first = await _first_list(client, db, user)
    from services import chat_learning
    chat_learning.set_enabled(db, user, False)
    _clear_chat_rows(db, user)
    target = _names(first["response"])[0]
    body, _ = await _gift(client, db, "top 5 games to gift me", provider_games=catalog)
    assert len(_names(body["response"])) == 5, "the answer itself is unchanged"
    await _gift(client, db, f"not interested in {target}", provider_games=catalog, history=_history(first))
    assert _chat_rows(db, user) == [] and _dismissals(db, user) == []


def _clear_chat_rows(db, user):
    for row in _chat_rows(db, user):
        db.delete(row)
    db.commit()


async def test_deleting_chat_data_removes_chat_deliveries_and_their_outcomes_only(client, db):
    from services import chat_learning
    from services.outcome_tracking import measure_outcomes
    user = make_user(db)
    seed_library(db, user, n=12)
    await _gift(client, db, provider_games=_catalog(db))
    chat = _chat_rows(db, user)
    other = RecommendationDelivered(user_id=user.id, game_id=chat[0].game_id, rank_position=1,
                                    recommendation_batch_id="discover-batch", model_version="tfidf_v1",
                                    ranking_config_version="baseline_v1")
    db.add(other)
    db.add(UserGame(user_id=user.id, game_id=chat[0].game_id, status="playing", playtime_minutes=90,
                    last_played=chat[0].delivered_at + timedelta(days=1)))
    db.commit()
    measure_outcomes(db, now=chat[0].delivered_at + timedelta(days=8), user_id=user.id)
    assert db.query(RecommendationOutcome).count() >= 1
    chat_ids = [c.id for c in chat]
    removed = chat_learning.delete_all(db, user)
    assert removed["deliveries"] == len(chat_ids)
    assert _chat_rows(db, user) == []
    assert db.query(RecommendationOutcome).filter(RecommendationOutcome.delivered_id.in_(chat_ids)).count() == 0
    assert db.query(RecommendationDelivered).filter_by(recommendation_batch_id="discover-batch").count() == 1


async def test_the_chat_data_delete_command_reports_the_deleted_deliveries(client, db):
    from services import chat_data_cli
    user = make_user(db)
    seed_library(db, user, n=12)
    await _gift(client, db, provider_games=_catalog(db))
    code, lines = chat_data_cli.run(["delete", "--yes"], db)
    assert code == 0 and "deleted chat pick records: 5" in lines
    assert _chat_rows(db, user) == []


async def test_a_retried_identical_request_does_not_deliver_the_same_picks_again(client, db):
    user = make_user(db)
    seed_library(db, user, n=12)
    catalog = _catalog(db)
    await _gift(client, db, provider_games=catalog)
    await _gift(client, db, provider_games=catalog)
    assert len(_chat_rows(db, user)) == 5


@pytest.mark.parametrize("message", [
    "i don't want to wait, tell me more about {name}",
    "skip to {name}",
    "i don't like grind, but {name}",
    "i have {name} on my wishlist and a long list of others",
])
async def test_wording_that_only_mentions_a_pick_is_not_feedback(client, db, message):
    user = make_user(db)
    catalog, first = await _first_list(client, db, user)
    target = _names(first["response"])[0]
    with _provider(catalog):
        await ask(client, message.format(name=target), FakeOllama("ok"), history=_history(first))
    assert _dismissals(db, user) == []


async def test_two_named_picks_are_both_dismissed(client, db):
    user = make_user(db)
    catalog, first = await _first_list(client, db, user)
    one, two = _names(first["response"])[:2]
    await _gift(client, db, f"i already have {one} and {two}", provider_games=catalog, history=_history(first))
    assert {db.get(Game, f.game_id).name for f in _dismissals(db, user)} == {one, two}
