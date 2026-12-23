"""The whole prompt (rules, history, facts, question) plus the 400 tokens the
model may write must fit the context window, or Ollama silently cuts the
FRONT of the prompt, which is where the facts are."""
import pytest

from llm.ollama_client import CHAT_NUM_CTX
from tests.chat.golden import CASES
from tests.chat.support import FakeOllama, ask, estimate_tokens, seed_library
from tests.conftest import make_user

pytestmark = pytest.mark.asyncio

ANSWER_BUDGET = 400  # options["num_predict"] in llm.ollama_client.chat


def _long_history():
    """The most history the server will forward: 6 turns, 2,400 characters."""
    turn = "x" * 400
    return [{"role": "user" if i % 2 == 0 else "assistant", "content": turn} for i in range(6)]


@pytest.mark.parametrize("size", [5, 300])
@pytest.mark.parametrize("case", CASES[::4], ids=lambda c: c.id)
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

    await ask(client, "How many games do I own?", fake, history=_long_history())

    assert "Games owned: 300" in fake.last_user_content
    assert fake.last_user_content.rstrip().endswith("Question: How many games do I own?")
