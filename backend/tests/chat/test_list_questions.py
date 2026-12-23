"""List questions are answered from the rows, and "which of those" stays inside
the previous list (QA report, flaws 3 and 4)."""
import pytest

from tests.chat.support import FakeOllama, ask, game_name, seed_library
from tests.conftest import make_user

pytestmark = pytest.mark.asyncio


async def test_top_five_most_played_is_listed_without_the_model(client, db):
    truth = seed_library(db, make_user(db), n=12)
    fake = FakeOllama("unused")
    response = await ask(client, "What are my top 5 most played games?", fake)
    body = response.json()
    assert fake.calls == [] and body["source"] == "direct"
    ranked = sorted(truth.games, key=lambda g: g["minutes"], reverse=True)[:5]
    positions = [body["response"].index(g["name"]) for g in ranked]
    assert positions == sorted(positions)


async def test_genres_played_most_are_answered_without_the_model(client, db):
    seed_library(db, make_user(db), n=12)
    fake = FakeOllama("unused")
    response = await ask(client, "Which genres do I play most?", fake)
    assert fake.calls == [] and response.json()["source"] == "direct"
    assert "most played genres" in response.json()["response"]


async def test_which_of_those_never_leaves_the_previous_list(client, db):
    truth = seed_library(db, make_user(db), n=12)
    named = [g for g in truth.games if "Role-playing (RPG)" in g["genres"]][:1]
    other = [g for g in truth.games if "Role-playing (RPG)" not in g["genres"]][:2]
    previous = ", ".join(g["name"] for g in named + other)
    history = [{"role": "user", "content": "list"}, {"role": "assistant", "content": previous + "."}]
    response = await ask(client, "Which of those are RPGs?", FakeOllama("unused"), history=history)
    text = response.json()["response"]
    assert named[0]["name"] in text
    assert all(g["name"] not in text for g in other)
