"""Opt-in: the golden questions against a REAL local model.

Skipped unless LIVE_OLLAMA_URL is set, so CI and a plain `pytest` never need
a model. Run it on the machine that has one (see docs/chat-testing.md):

    LIVE_OLLAMA_URL=http://localhost:11434 LIVE_OLLAMA_MODEL=openhermes \
      python -m pytest tests/chat -m live_model -s

It prints the question, the answer and the wait for each case. A case fails
when the model client raised any error (the app would otherwise turn that
into an apology and the test would still see text), when the answer is
empty, or when the wait passes the app's own 90 second client timeout. The
app's number checks run as in production; this test does not re-check them.
"""
import os
import time

import httpx
import pytest

from tests.chat.golden import CASES
from tests.chat.support import ask, seed_library
from tests.conftest import make_user

pytestmark = [
    pytest.mark.live_model,
    pytest.mark.asyncio,
    pytest.mark.skipif(not os.environ.get("LIVE_OLLAMA_URL"), reason="set LIVE_OLLAMA_URL to run against a real model"),
]

CLIENT_TIMEOUT_SECONDS = 90


class HttpOllama:
    """The one method of the Ollama client that chat() uses, over plain HTTP
    (the test suite replaces the `ollama` package with a stub)."""

    def __init__(self, base_url: str):
        self.base_url = base_url.rstrip("/")
        self.last_seconds = 0.0
        #: Every exception the model call raised. The app swallows these, so
        #: the test must look here, not at the HTTP response.
        self.errors: list[BaseException] = []

    def chat(self, *, model, messages, options=None, **_):
        started = time.monotonic()
        try:
            reply = httpx.post(
                f"{self.base_url}/api/chat",
                json={"model": os.environ.get("LIVE_OLLAMA_MODEL", model), "messages": messages,
                      "options": options or {}, "stream": False},
                timeout=CLIENT_TIMEOUT_SECONDS,
            )
            reply.raise_for_status()
            return reply.json()
        except BaseException as exc:
            self.errors.append(exc)
            raise
        finally:
            self.last_seconds = time.monotonic() - started


@pytest.mark.parametrize("case", CASES, ids=lambda c: c.id)
async def test_golden_question_on_a_real_model(client, db, case):
    truth = seed_library(db, make_user(db), n=12)
    question = case.question.replace("{title}", truth.games[3]["name"])
    model = HttpOllama(os.environ["LIVE_OLLAMA_URL"])

    response = await ask(client, question, model)  # type: ignore[arg-type]

    answer = response.json()["response"]
    print(f"\n[{case.id}] {model.last_seconds:5.1f}s  Q: {question}\n    A: {answer}")
    assert model.errors == [], f"the model call failed: {model.errors!r}"
    assert response.status_code == 200
    assert answer.strip() != ""
    assert model.last_seconds < CLIENT_TIMEOUT_SECONDS
