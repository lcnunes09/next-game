"""A recommendation never names a game the player already finished or dropped
(QA report, X5). The candidates are chosen from the rows, and a sentence that
names any other library game is removed."""
import pytest

from tests.chat.support import FakeOllama, ask, seed_library
from tests.conftest import make_user

pytestmark = pytest.mark.asyncio

QUESTIONS = ["Which games should I play next?", "Recommend something to play", "What should I play tonight?"]


@pytest.mark.parametrize("question", QUESTIONS)
async def test_the_candidates_never_include_played_or_abandoned_games(client, db, question):
    truth = seed_library(db, make_user(db), n=12)
    fake = FakeOllama("ok")
    await ask(client, question, fake)
    block = fake.last_user_content.split("Games you could pick next")[1].split("\n\n")[0]
    for game in truth.games:
        if game["status"] in ("played", "abandoned"):
            assert game["name"] not in block
        elif game["status"] in ("backlog", "paused", "playing"):
            assert game["name"] in block


async def test_a_suggestion_of_a_played_game_is_removed(client, db):
    truth = seed_library(db, make_user(db), n=12)
    played = next(g["name"] for g in truth.games if g["status"] == "played")
    response = await ask(client, "Which games should I play next?", FakeOllama(f"Try {played}, it is great."))
    assert played not in response.json()["response"]


async def test_a_suggestion_from_the_candidates_survives(client, db):
    truth = seed_library(db, make_user(db), n=12)
    backlog = next(g["name"] for g in truth.games if g["status"] == "backlog")
    response = await ask(client, "Which games should I play next?", FakeOllama(f"You could start {backlog}."))
    assert backlog in response.json()["response"]
