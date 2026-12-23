"""What the player gets when the model fails, answers with nothing or is fed
bad input. Cases marked `xfail(strict=True)` describe behaviour that is
wrong today; the fix removes the mark in the same change, so a fix that does
not work fails the suite and a fix nobody marked also fails it."""
import pytest

from tests.chat.support import FakeOllama, ask, seed_library
from tests.conftest import make_user

pytestmark = pytest.mark.asyncio


class TestModelUnavailable:
    @pytest.mark.xfail(strict=True, reason="assessment improvement 1: model failure returned as a normal answer")
    async def test_a_failing_model_is_an_error_status_not_a_normal_answer(self, client, db):
        seed_library(db, make_user(db))
        response = await ask(client, "How many games do I own?", FakeOllama(error=ConnectionError("refused")))
        assert response.status_code == 503

    @pytest.mark.xfail(strict=True, reason="assessment improvement 1: address leaked in the reply")
    async def test_the_internal_model_address_is_never_shown(self, client, db):
        seed_library(db, make_user(db))
        response = await ask(client, "How many games do I own?", FakeOllama(error=ConnectionError("refused")))
        assert "test-ollama" not in response.text
        assert "11434" not in response.text

    @pytest.mark.xfail(strict=True, reason="assessment improvement 1: timeout and outage look the same")
    async def test_a_timeout_and_an_outage_are_told_apart(self, client, db):
        seed_library(db, make_user(db))
        down = await ask(client, "How many games do I own?", FakeOllama(error=ConnectionError("refused")))
        slow = await ask(client, "How many games do I own?", FakeOllama(error=TimeoutError("read timed out")))
        assert down.status_code == 503
        assert slow.status_code == 504
        assert down.json()["detail"] != slow.json()["detail"]


class TestEmptyReply:
    @pytest.mark.xfail(strict=True, reason="assessment improvement 2: empty model reply returned as the answer")
    @pytest.mark.parametrize("reply", ["", "   \n  "])
    async def test_an_empty_model_reply_is_never_returned_as_the_answer(self, client, db, reply):
        seed_library(db, make_user(db))
        response = await ask(client, "Tell me a fun fact about RPGs.", FakeOllama(reply))
        assert response.status_code == 200
        assert response.json()["response"].strip() != ""

    async def test_verified_an_empty_turn_in_history_breaks_the_next_message_today(self, client, db):
        """The assessment's first "verify" item: the page stores an empty
        assistant turn and sends it back, and the schema refuses it."""
        seed_library(db, make_user(db))
        history = [{"role": "user", "content": "hello"}, {"role": "assistant", "content": ""}]
        response = await ask(client, "How many games do I own?", FakeOllama("ok"), history=history)
        assert response.status_code == 422  # wrong for the player; the fix flips this to 200


class TestOversizedInput:
    async def test_verified_a_501_character_message_is_refused_with_422(self, client, db):
        """The assessment's second "verify" item: the limit exists on the
        server, so the page must stop the paste before it is sent."""
        seed_library(db, make_user(db))
        response = await ask(client, "x" * 501, FakeOllama("ok"))
        assert response.status_code == 422

    async def test_a_500_character_message_is_accepted(self, client, db):
        seed_library(db, make_user(db))
        response = await ask(client, "x" * 500, FakeOllama("ok"))
        assert response.status_code == 200

    async def test_an_empty_message_is_refused(self, client, db):
        seed_library(db, make_user(db))
        response = await ask(client, "", FakeOllama("ok"))
        assert response.status_code == 422


class TestSlowModel:
    async def test_a_slow_answer_is_still_delivered_when_the_model_finishes(self, client, db):
        """The fake records the wait instead of sleeping; the app must not
        add its own failure on a reply that did arrive."""
        seed_library(db, make_user(db))
        fake = FakeOllama("Your library has 12 games.", simulated_seconds=85)
        response = await ask(client, "How many games do I own?", fake)
        assert response.status_code == 200
        assert response.json()["response"] == "Your library has 12 games."
