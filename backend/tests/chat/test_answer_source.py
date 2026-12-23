"""How an answer was made is part of the response, so the page can say so
(specs/chat-visible-grounding.md, phase 1)."""
import pytest

from tests.chat.support import FakeOllama, ask, seed_library
from tests.conftest import make_user

pytestmark = pytest.mark.asyncio


async def test_an_untouched_answer_is_from_the_model(client, db):
    truth = seed_library(db, make_user(db))
    response = await ask(client, "How many games do I own, and what should I play?", FakeOllama(f"You own {truth.total} games."))
    body = response.json()
    assert body["source"] == "model"
    assert body["dropped_sentences"] == 0


async def test_a_general_answer_is_from_the_model_and_never_checked(client, db):
    seed_library(db, make_user(db))
    response = await ask(client, "What makes Souls games special?", FakeOllama("They have 3 big ideas."))
    assert response.json()["source"] == "model"


async def test_a_sentence_removed_makes_the_answer_checked(client, db):
    truth = seed_library(db, make_user(db))
    reply = f"You own {truth.total} games. You also own 7777 DLC packs."
    response = await ask(client, "How many games do I own, and what should I play?", FakeOllama(reply))
    body = response.json()
    assert body["source"] == "model_checked"
    assert body["dropped_sentences"] == 1
    assert "7777" not in body["response"]


async def test_nothing_surviving_gives_facts_only_when_there_are_fact_lines(client, db):
    seed_library(db, make_user(db))
    response = await ask(client, "Which RPGs are in my backlog?", FakeOllama("You have 7777 of those."))
    body = response.json()
    assert body["source"] == "facts_only"
    assert body["dropped_sentences"] == 1
    assert "backlog" in body["response"]


async def test_nothing_surviving_and_no_fact_lines_is_unreliable_not_facts(client, db):
    seed_library(db, make_user(db))
    response = await ask(client, "How many games do I own, and what should I play?", FakeOllama("You own 7777 games."))
    body = response.json()
    assert body["source"] == "unreliable"
    assert "couldn't answer that reliably" in body["response"]


async def test_an_empty_model_reply_is_a_notice_not_a_model_answer(client, db):
    seed_library(db, make_user(db))
    response = await ask(client, "Tell me a fun fact.", FakeOllama(""))
    assert response.json()["source"] == "notice"


async def test_a_plain_count_is_answered_without_the_model(client, db):
    truth = seed_library(db, make_user(db))
    fake = FakeOllama(error=ConnectionError("the model is down"))
    response = await ask(client, "How many games do I own?", fake)
    assert response.status_code == 200
    assert response.json()["source"] == "direct"
    assert str(truth.total) in response.json()["response"]
    assert fake.calls == []


async def test_a_plain_count_does_not_wait_for_a_model_slot(client, db):
    from unittest.mock import patch
    from services.rate_limiter import RateLimitTimeout

    seed_library(db, make_user(db))
    with patch("api.llm_router.acquire", side_effect=RateLimitTimeout("busy")):
        response = await ask(client, "How many games do I own?", FakeOllama("unused"))
    assert response.status_code == 200
    assert response.json()["source"] == "direct"


async def test_a_plain_count_still_respects_the_ai_switch(client, db, monkeypatch):
    from config import get_settings

    seed_library(db, make_user(db))
    monkeypatch.setattr(get_settings(), "ai_enabled", False)
    response = await ask(client, "How many games do I own?", FakeOllama("unused"))
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "ai_off"


async def test_a_one_game_answer_still_respects_the_ai_switch(client, db, monkeypatch):
    from config import get_settings
    from tests.chat.support import game_name

    seed_library(db, make_user(db))
    monkeypatch.setattr(get_settings(), "ai_enabled", False)
    response = await ask(client, f"Have I finished {game_name(3)}?", FakeOllama("unused"))
    assert response.status_code == 503
