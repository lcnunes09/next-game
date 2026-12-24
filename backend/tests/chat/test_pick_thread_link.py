"""Chat pick records belong to the chat thread that made them
(specs/grounded-chat-picks.md, "Pick records follow their thread").

Deleting one thread removes the pick records and measured outcomes it made;
records made before the link existed stay, as unlinked rows; the "delete all
chat data" command still removes everything; Discover rows are never touched.
"""
from unittest.mock import patch

import pytest

from models import RecommendationDelivered, RecommendationOutcome
from services import chat_learning
from tests.chat.support import ALREADY_SAID, FakeOllama, ask, seed_library
from tests.chat.test_gift_picks import GIFT_QUESTION, _catalog, _provider
from tests.conftest import make_user

pytestmark = pytest.mark.asyncio


def _rows(db, user, thread=None):
    db.expire_all()
    q = db.query(RecommendationDelivered).filter(
        RecommendationDelivered.user_id == user.id, RecommendationDelivered.context == "chat")
    if thread is not None:
        q = q.filter(RecommendationDelivered.chat_thread_id == thread)
    return q.all()


async def _gift_in(client, db, thread, games, message=GIFT_QUESTION):
    with _provider(games):
        response = await ask(client, message, FakeOllama("unused"), history=ALREADY_SAID, thread_id=thread)
    assert response.status_code == 200


async def test_deliveries_store_the_thread_they_were_made_in(client, db):
    user = make_user(db)
    seed_library(db, user, n=12)
    await _gift_in(client, db, "thread-a", _catalog(db))
    assert len(_rows(db, user, "thread-a")) == 5


async def test_a_request_without_a_thread_stores_an_unlinked_delivery(client, db):
    user = make_user(db)
    seed_library(db, user, n=12)
    with _provider(_catalog(db)):
        await ask(client, GIFT_QUESTION, FakeOllama("unused"), history=ALREADY_SAID)
    rows = _rows(db, user)
    assert len(rows) == 5 and all(r.chat_thread_id is None for r in rows)


async def test_deleting_a_thread_removes_its_picks_and_outcomes_only(client, db):
    user = make_user(db)
    seed_library(db, user, n=12)
    catalog = _catalog(db)
    await _gift_in(client, db, "thread-a", catalog)
    await _gift_in(client, db, "thread-b", catalog[5:] + catalog[:5], "Gift ideas for me: give me 2 games to ask for")
    legacy = RecommendationDelivered(user_id=user.id, game_id=catalog[0].id, rank_position=1, recommendation_batch_id="old",
                                     model_version="m", ranking_config_version="c", context="chat")
    discover = RecommendationDelivered(user_id=user.id, game_id=catalog[0].id, rank_position=1, recommendation_batch_id="d",
                                       model_version="m", ranking_config_version="c", context=None)
    db.add_all([legacy, discover])
    db.commit()
    a_ids = [r.id for r in _rows(db, user, "thread-a")]
    db.add(RecommendationOutcome(user_id=user.id, delivered_id=a_ids[0], game_id=catalog[0].id, played_within_7d=True))
    db.commit()
    kept_b = len(_rows(db, user, "thread-b"))
    await client.put("/api/chats/thread-a", json={"title": "t", "messages": []})
    assert (await client.delete("/api/chats/thread-a")).status_code == 204
    assert _rows(db, user, "thread-a") == []
    assert len(_rows(db, user, "thread-b")) == kept_b and kept_b > 0
    assert legacy.id in {r.id for r in _rows(db, user)}
    assert db.query(RecommendationDelivered).filter(RecommendationDelivered.id == discover.id).count() == 1
    assert db.query(RecommendationOutcome).count() == 0


async def test_chat_data_delete_still_removes_linked_and_unlinked_rows(client, db):
    user = make_user(db)
    seed_library(db, user, n=12)
    await _gift_in(client, db, "thread-a", _catalog(db))
    db.add(RecommendationDelivered(user_id=user.id, game_id=_catalog(db)[0].id, rank_position=1, recommendation_batch_id="old",
                                   model_version="m", ranking_config_version="c", context="chat"))
    db.commit()
    result = chat_learning.delete_all(db, user)
    assert result["deliveries"] == 6 and _rows(db, user) == []


async def test_another_users_thread_with_the_same_id_is_untouched(client, db):
    user = make_user(db)
    seed_library(db, user, n=12)
    other = make_user(db, steam_id="76561198000000999", name="Other")
    game = _catalog(db)[0]
    db.add(RecommendationDelivered(user_id=other.id, game_id=game.id, rank_position=1, recommendation_batch_id="x",
                                   model_version="m", ranking_config_version="c", context="chat", chat_thread_id="thread-a"))
    db.commit()
    await client.delete("/api/chats/thread-a")
    assert len(_rows(db, other, "thread-a")) == 1


async def test_the_same_pick_in_two_threads_keeps_a_record_for_each(client, db):
    user = make_user(db)
    seed_library(db, user, n=12)
    catalog = _catalog(db)
    await _gift_in(client, db, "thread-a", catalog)
    await _gift_in(client, db, "thread-b", catalog)
    assert len(_rows(db, user, "thread-a")) == 5 and len(_rows(db, user, "thread-b")) == 5
    await client.put("/api/chats/thread-a", json={"title": "t", "messages": []})
    await client.delete("/api/chats/thread-a")
    assert len(_rows(db, user, "thread-b")) == 5


async def test_a_retry_inside_one_thread_is_still_not_delivered_twice(client, db):
    user = make_user(db)
    seed_library(db, user, n=12)
    catalog = _catalog(db)
    await _gift_in(client, db, "thread-a", catalog)
    await _gift_in(client, db, "thread-a", catalog)
    assert len(_rows(db, user, "thread-a")) == 5


async def test_a_thread_delete_removes_turns_and_pick_records_in_one_transaction(client, db):
    """If removing the pick records fails, the turns are not deleted either."""
    from models import ChatTurn
    user = make_user(db)
    seed_library(db, user, n=12)
    await _gift_in(client, db, "thread-a", _catalog(db))
    assert db.query(ChatTurn).filter(ChatTurn.thread_id == "thread-a").count() == 1
    from services import chat_pick_tracking
    original = db.query
    with patch.object(chat_pick_tracking, "delete_chat_deliveries", side_effect=RuntimeError("boom")):
        with pytest.raises(RuntimeError):
            chat_learning.delete_thread(db, user, "thread-a")
    db.rollback()
    assert db.query(ChatTurn).filter(ChatTurn.thread_id == "thread-a").count() == 1
    assert len(_rows(db, user, "thread-a")) == 5
    assert chat_learning.delete_thread(db, user, "thread-a") == 1
    assert _rows(db, user, "thread-a") == []
