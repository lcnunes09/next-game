"""The whole prompt (rules, history, facts, question) plus the 400 tokens the
model may write must fit the context window, or Ollama silently cuts the
FRONT of the prompt, which is where the facts are."""
import pytest

from llm.ollama_client import CHAT_NUM_CTX
from tests.chat.golden import CASES, is_direct
from tests.chat.support import FakeOllama, ask, estimate_tokens, seed_library
from tests.conftest import make_user

pytestmark = pytest.mark.asyncio

ANSWER_BUDGET = 400  # options["num_predict"] in llm.ollama_client.chat


def _long_history():
    """The most history the server will forward: 6 turns, 2,400 characters."""
    turn = "x" * 400
    return [{"role": "user" if i % 2 == 0 else "assistant", "content": turn} for i in range(6)]


@pytest.mark.parametrize("size", [5, 300])
@pytest.mark.parametrize("case", [c for c in CASES if not is_direct(c.question)][::4], ids=lambda c: c.id)
async def test_prompt_fits_the_context_window(client, db, size, case):
    truth = seed_library(db, make_user(db), n=size)
    fake = FakeOllama("ok")
    question = case.question.replace("{title}", truth.games[3]["name"])

    response = await ask(client, question, fake, history=_long_history())

    assert response.status_code == 200
    used = estimate_tokens(fake.last_messages)
    assert used + ANSWER_BUDGET <= CHAT_NUM_CTX, f"{used} prompt tokens + {ANSWER_BUDGET} answer > {CHAT_NUM_CTX}"
    assert fake.calls[0]["options"]["num_ctx"] == CHAT_NUM_CTX


async def test_the_facts_are_in_the_last_message_even_with_a_huge_library(client, db):
    seed_library(db, make_user(db), n=300)
    fake = FakeOllama("ok")

    await ask(client, "How many games do I own, and what should I play?", fake, history=_long_history())

    assert "Games owned: 300" in fake.last_user_content
    assert fake.last_user_content.rstrip().endswith("Question: How many games do I own, and what should I play?")


async def test_a_thirty_turn_thread_keeps_the_prompt_small_and_the_facts_current(client, db):
    """Only the last turns go back to the model, however long the thread is."""
    seed_library(db, make_user(db), n=12)
    history = [
        {"role": "user" if i % 2 == 0 else "assistant", "content": f"turn {i} " + "y" * 90}
        for i in range(10)  # the request schema caps history at 10 turns; the page sends the last 10 of 30
    ]
    fake = FakeOllama("ok")

    response = await ask(client, "How many games do I own, and what should I play?", fake, history=history)

    assert response.status_code == 200
    sent = fake.last_messages
    assert len(sent) <= 1 + 6 + 1  # system rules, at most 6 history turns, the question
    assert "turn 0 " not in " ".join(m["content"] for m in sent)
    assert "Games owned: 12" in sent[-1]["content"]


async def test_a_pronoun_resolves_to_a_game_named_eight_turns_earlier(client, db):
    from tests.chat.support import game_name

    seed_library(db, make_user(db), n=12)
    named = game_name(3)
    history = [{"role": "user", "content": f"Tell me about {named}"}, {"role": "assistant", "content": "It is in your library."}]
    history += [
        {"role": "user" if i % 2 == 0 else "assistant", "content": f"filler {i}"} for i in range(6)
    ]
    fake = FakeOllama("ok")

    await ask(client, "Have I finished it, and is it good?", fake, history=history)

    assert f"{named} — owned: yes" in fake.last_user_content
