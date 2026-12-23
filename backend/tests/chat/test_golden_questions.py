"""Golden questions: the facts reach the model, true answers survive, and
invented numbers never reach the player. The model is a script (FakeOllama),
so this runs everywhere; the same set runs against a real model through
test_live_model.py.
"""
import pytest

import re

from tests.chat.golden import CASES, INVENTED, is_direct
from tests.chat.support import FakeOllama, ask, seed_library
from tests.conftest import make_user

pytestmark = pytest.mark.asyncio


def _question(case, truth):
    return case.question.replace("{title}", truth.games[3]["name"])


@pytest.mark.parametrize("case", CASES, ids=lambda c: c.id)
async def test_facts_reach_the_model_and_true_answers_survive(client, db, case):
    truth = seed_library(db, make_user(db), n=12)
    fake = FakeOllama(case.faithful(truth))

    response = await ask(client, _question(case, truth), fake)

    assert response.status_code == 200
    if is_direct(_question(case, truth)):
        # A plain count or total is computed from the rows and never sent to
        # the model: every figure a true answer has must be in the reply.
        assert fake.calls == []
        assert response.json()["source"] == "direct"
        for figure in re.findall(r"\d+(?:\.\d+)?", case.faithful(truth)):
            assert figure in response.json()["response"]
        return
    for expected in case.prompt_has(truth):
        assert expected in fake.last_user_content
    assert response.json()["response"] == case.faithful(truth)


@pytest.mark.parametrize("case", CASES, ids=lambda c: c.id)
async def test_invented_numbers_never_reach_the_player(client, db, case):
    truth = seed_library(db, make_user(db), n=12)
    fake = FakeOllama(case.fabricated)

    response = await ask(client, _question(case, truth), fake)

    assert response.status_code == 200
    assert INVENTED not in response.json()["response"]
    assert response.json()["response"].strip() != ""


async def test_the_set_is_large_enough_to_mean_something():
    assert len(CASES) >= 35
    assert len({c.id for c in CASES}) == len(CASES)
