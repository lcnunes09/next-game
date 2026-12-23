"""Chat turns are kept locally and can be rated and corrected; deleting a
thread deletes them (specs/chat-visible-grounding.md, L1)."""
import pytest

from models import ChatFeedback, ChatTurn, User
from services import chat_learning
from tests.chat.support import FakeOllama, ask, seed_library
from tests.conftest import make_user

pytestmark = pytest.mark.asyncio


async def test_an_answered_question_is_stored_and_its_turn_id_returned(client, db):
    seed_library(db, make_user(db))
    response = await ask(client, "How many games do I own?", FakeOllama("unused"))
    turn = db.query(ChatTurn).one()
    assert response.json()["turn_id"] == turn.id
    assert turn.source == "direct" and "own" in turn.answer


async def test_nothing_is_stored_when_learning_is_off(client, db):
    user = make_user(db)
    seed_library(db, user)
    chat_learning.set_enabled(db, user, False)
    response = await ask(client, "How many games do I own?", FakeOllama("unused"))
    assert response.json()["turn_id"] is None
    assert db.query(ChatTurn).count() == 0


async def test_a_blank_message_is_not_stored(client, db):
    seed_library(db, make_user(db))
    await ask(client, "😀", FakeOllama("unused"))
    assert db.query(ChatTurn).count() == 0


async def test_feedback_is_saved_on_the_turn(client, db):
    seed_library(db, make_user(db))
    turn_id = (await ask(client, "How many games do I own?", FakeOllama("unused"))).json()["turn_id"]
    response = await client.post("/api/llm/chat/feedback", json={"turn_id": turn_id, "rating": -1, "correction": "I own 4"})
    assert response.status_code == 204
    row = db.query(ChatFeedback).one()
    assert (row.rating, row.correction) == (-1, "I own 4")


async def test_feedback_on_someone_elses_turn_is_not_found(client, db):
    seed_library(db, make_user(db))
    other = User(display_name="Other")
    db.add(other)
    db.commit()
    turn = chat_learning.record_turn(db, other, thread_id=None, question="q", answer="a", source="model",
                                     dropped_sentences=0, selectors="", model_ms=0)
    response = await client.post("/api/llm/chat/feedback", json={"turn_id": turn.id, "rating": 1})
    assert response.status_code == 404


async def test_a_bad_rating_is_refused(client, db):
    seed_library(db, make_user(db))
    turn_id = (await ask(client, "How many games do I own?", FakeOllama("unused"))).json()["turn_id"]
    response = await client.post("/api/llm/chat/feedback", json={"turn_id": turn_id, "rating": 7})
    assert response.status_code == 422


async def test_the_thread_id_is_kept_and_deleting_the_thread_deletes_its_turns(client, db):
    seed_library(db, make_user(db))
    body = {"message": "How many games do I own?", "thread_id": "abc-123"}
    from tests.chat.support import model_stub
    with model_stub(FakeOllama("unused")):
        await client.post("/api/llm/chat", json=body)
    assert db.query(ChatTurn).one().thread_id == "abc-123"
    await client.put("/api/chats/abc-123", json={"title": "t", "messages": []})
    response = await client.delete("/api/chats/abc-123")
    assert response.status_code == 204
    assert db.query(ChatTurn).count() == 0


async def test_feedback_is_not_saved_while_learning_is_off(client, db):
    user = make_user(db)
    seed_library(db, user)
    turn_id = (await ask(client, "How many games do I own?", FakeOllama("unused"))).json()["turn_id"]
    chat_learning.set_enabled(db, user, False)
    response = await client.post("/api/llm/chat/feedback", json={"turn_id": turn_id, "rating": 1})
    assert response.status_code == 409
    assert db.query(ChatFeedback).count() == 0
