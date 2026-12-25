"""The chat-learning switch over HTTP (specs/cli-command-groups.md): read the
state with counts and turn it on or off. Deleting what was saved stays a
command run on this computer, so there is no endpoint for it."""
import pytest

from services import chat_learning
from tests.conftest import make_user

pytestmark = pytest.mark.asyncio


@pytest.fixture
def user(db):
    return make_user(db)


async def test_the_state_is_on_by_default_and_shows_counts_only(client, user):
    body = (await client.get("/api/llm/chat/learning")).json()
    assert body == {"enabled": True, "turns": 0, "feedback": 0, "glossary": 0, "retention_months": chat_learning.RETENTION_MONTHS}


async def test_it_can_be_turned_off_and_on_again(client, db, user):
    r = await client.put("/api/llm/chat/learning", json={"enabled": False})
    assert r.status_code == 200
    assert r.json()["enabled"] is False
    db.refresh(user)
    assert chat_learning.is_on(user) is False
    r = await client.put("/api/llm/chat/learning", json={"enabled": True})
    assert r.json()["enabled"] is True
    db.refresh(user)
    assert chat_learning.is_on(user) is True


async def test_turning_it_off_keeps_what_was_already_saved(client, db, user):
    chat_learning.record_turn(db, user, thread_id="t", question="q", answer="a", source="facts",
                              dropped_sentences=0, selectors="", model_ms=1)
    body = (await client.put("/api/llm/chat/learning", json={"enabled": False})).json()
    assert body["turns"] == 1


async def test_a_body_that_is_not_a_boolean_is_refused(client, user):
    r = await client.put("/api/llm/chat/learning", json={"enabled": "maybe"})
    assert r.status_code == 422
    r = await client.put("/api/llm/chat/learning", json={})
    assert r.status_code == 422


async def test_there_is_no_delete_endpoint(client, user):
    r = await client.delete("/api/llm/chat/learning")
    assert r.status_code == 405


async def test_the_switch_and_counts_belong_to_the_signed_in_account_only(client, db, user):
    other = make_user(db, steam_id="76561198000000042")
    chat_learning.record_turn(db, other, thread_id="t", question="q", answer="a", source="facts",
                              dropped_sentences=0, selectors="", model_ms=1)
    body = (await client.put("/api/llm/chat/learning", json={"enabled": False})).json()
    assert body["turns"] == 0
    db.refresh(other)
    assert chat_learning.is_on(other) is True
