"""What the player gets when the model fails, answers with nothing or is fed
bad input. Cases marked `xfail(strict=True)` describe behaviour that is
wrong today; the fix removes the mark in the same change, so a fix that does
not work fails the suite and a fix nobody marked also fails it."""
import pytest

from tests.chat.support import FakeOllama, ask, seed_library
from tests.conftest import make_user

pytestmark = pytest.mark.asyncio

class TestModelUnavailable:
    async def test_a_failing_model_is_an_error_status_not_a_normal_answer(self, client, db):
        seed_library(db, make_user(db))
        response = await ask(client, "How many games do I own, and what should I play?", FakeOllama(error=ConnectionError("refused")))
        assert response.status_code == 503

    async def test_the_internal_model_address_is_never_shown(self, client, db):
        seed_library(db, make_user(db))
        response = await ask(client, "How many games do I own, and what should I play?", FakeOllama(error=ConnectionError("refused")))
        assert "test-ollama" not in response.text
        assert "11434" not in response.text

    async def test_a_timeout_and_an_outage_are_told_apart(self, client, db):
        seed_library(db, make_user(db))
        down = await ask(client, "How many games do I own, and what should I play?", FakeOllama(error=ConnectionError("refused")))
        slow = await ask(client, "How many games do I own, and what should I play?", FakeOllama(error=TimeoutError("read timed out")))
        assert down.status_code == 503
        assert slow.status_code == 504
        assert down.json()["detail"] != slow.json()["detail"]


class TestEmptyReply:
    @pytest.mark.parametrize("reply", ["", "   \n  "])
    async def test_an_empty_model_reply_is_never_returned_as_the_answer(self, client, db, reply):
        seed_library(db, make_user(db))
        response = await ask(client, "Tell me a fun fact about RPGs.", FakeOllama(reply))
        assert response.status_code == 200
        assert response.json()["response"].strip() != ""

    async def test_an_empty_turn_in_history_no_longer_breaks_the_next_message(self, client, db):
        """The assessment's first "verify" item: it was real (the schema
        refused the empty turn with a 422, so a thread stayed broken for up
        to six messages). The server now accepts the turn and drops it."""
        seed_library(db, make_user(db))
        history = [{"role": "user", "content": "hello"}, {"role": "assistant", "content": ""}]
        response = await ask(client, "How many games do I own, and what should I play?", FakeOllama("ok"), history=history)
        assert response.status_code == 200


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
        response = await ask(client, "How many games do I own, and what should I play?", fake)
        assert response.status_code == 200
        assert response.json()["response"] == "Your library has 12 games."


class TestCutOffAnswers:
    async def test_an_answer_cut_off_by_the_length_limit_ends_on_a_whole_sentence_and_says_so(self, client, db):
        seed_library(db, make_user(db))
        fake = FakeOllama("Hollow Knight is a metroidvania. It is known for its hand-drawn art and a haunting sc",
                          done_reason="length")
        response = await ask(client, "Tell me about Hollow Knight.", fake)
        answer = response.json()["response"]
        assert answer.startswith("Hollow Knight is a metroidvania.")
        assert "haunting sc" not in answer
        assert "cut short" in answer

    async def test_a_complete_answer_is_left_alone(self, client, db):
        seed_library(db, make_user(db))
        response = await ask(client, "Tell me about Hollow Knight.", FakeOllama("A metroidvania.", done_reason="stop"))
        assert response.json()["response"] == "A metroidvania."

    async def test_a_cut_off_answer_with_no_whole_sentence_is_kept_and_flagged(self, client, db):
        seed_library(db, make_user(db))
        response = await ask(client, "Tell me about Hollow Knight.", FakeOllama("A long answer that never", done_reason="length"))
        answer = response.json()["response"]
        assert answer.startswith("A long answer that never")
        assert "cut short" in answer
