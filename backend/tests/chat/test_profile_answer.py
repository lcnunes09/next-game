"""The "how do you see my game profile?" answer (specs/grounded-chat-picks.md).

The failure this comes from: a two-paragraph answer made of the totals and a
guess ("a varied gaming schedule", "values exploration, creativity and
immersion") with no genre, no status split and no recent activity. The
profile is written by the backend from the player's own rows, every sentence
is a fact or a plainly stated gap, and the requested length is honoured.
"""
import re

import pytest

from tests.chat.support import FakeOllama, ask, seed_library
from tests.conftest import make_user

pytestmark = pytest.mark.asyncio

QUESTION = "how do you see my game profile? write at least 2 paragraphs from what you know"
UNSUPPORTED = (
    "testament", "dedication", "varied gaming schedule", "values exploration", "creativity",
    "immersion", "depending on your mood", "impressive", "gamer who",
)


def _paragraphs(text: str) -> list[str]:
    return [p for p in re.split(r"\n\s*\n", text.strip()) if p.strip()]


async def _profile(client, db, message=QUESTION, *, rated=False):
    user = make_user(db)
    truth = seed_library(db, user, n=24)
    if rated:
        pass
    fake = FakeOllama("MODEL SHOULD NOT BE USED")
    response = await ask(client, message, fake)
    assert response.status_code == 200
    return response.json(), truth, fake


async def test_at_least_two_paragraphs_when_asked(client, db):
    body, _, fake = await _profile(client, db)
    assert len(_paragraphs(body["response"])) >= 2
    assert fake.calls == []


@pytest.mark.parametrize("message,minimum", [
    ("describe my game profile in 3 paragraphs", 3),
    ("describe my gaming profile in four paragraphs", 4),
])
async def test_the_requested_paragraph_count_is_honoured(client, db, message, minimum):
    body, _, _ = await _profile(client, db, message)
    assert len(_paragraphs(body["response"])) == minimum


async def test_the_top_genres_come_with_their_real_hours(client, db):
    body, truth, _ = await _profile(client, db)
    by_genre: dict[str, int] = {}
    for g in truth.games:
        for genre in g["genres"]:
            by_genre[genre] = by_genre.get(genre, 0) + g["minutes"]
    top = max(by_genre, key=by_genre.get)
    assert top in body["response"]
    assert f"{round(by_genre[top] / 60, 1)}h" in body["response"]


async def test_most_played_games_come_with_their_real_hours(client, db):
    body, truth, _ = await _profile(client, db)
    ranked = sorted(truth.games, key=lambda g: -g["minutes"])[:3]
    for game in ranked:
        assert game["name"] in body["response"]
        assert truth.hours(game) in body["response"]


async def test_the_status_split_and_the_backlog_are_real(client, db):
    body, truth, _ = await _profile(client, db)
    text = body["response"]
    assert f"{truth.total} games" in text
    assert f"{truth.count('backlog')} " in text
    assert f"{truth.count('abandoned')} " in text
    assert f"{truth.count('played')} " in text


async def test_missing_ratings_are_stated_plainly(client, db):
    user = make_user(db)
    truth = seed_library(db, user, n=24)
    from models import UserGame
    for row in db.query(UserGame).all():
        row.personal_rating = None
    db.commit()
    response = await ask(client, QUESTION, FakeOllama("unused"))
    assert "no ratings" in response.json()["response"].lower() or "not rated" in response.json()["response"].lower()


async def test_ratings_are_cited_when_they_exist(client, db):
    body, truth, _ = await _profile(client, db)
    rated = truth.rated
    assert rated, "the seeded library must hold ratings for this test"
    assert f"{len(rated)} " in body["response"]


async def test_recent_activity_names_the_latest_played_game_and_its_date(client, db):
    body, truth, _ = await _profile(client, db)
    latest = max((g for g in truth.games if g["last_played"]), key=lambda g: g["last_played"])
    assert latest["name"] in body["response"]
    assert latest["last_played"].date().isoformat() in body["response"]


async def test_no_unsupported_traits_or_filler(client, db):
    body, _, _ = await _profile(client, db)
    text = body["response"].lower()
    assert not any(phrase in text for phrase in UNSUPPORTED)


async def test_an_empty_library_says_so_and_invents_nothing(client, db):
    make_user(db)
    response = await ask(client, QUESTION, FakeOllama("unused"))
    text = response.json()["response"]
    assert "no games" in text.lower() or "empty" in text.lower()


async def test_a_profile_answer_is_stored_only_while_learning_is_on(client, db):
    from models import ChatTurn, User
    from services import chat_learning
    user = make_user(db)
    seed_library(db, user, n=24)
    body = (await ask(client, QUESTION, FakeOllama("unused"))).json()
    assert body["turn_id"] is not None and db.query(ChatTurn).one().source == "direct"
    chat_learning.set_enabled(db, db.query(User).first(), False)
    body = (await ask(client, QUESTION, FakeOllama("unused"))).json()
    assert body["turn_id"] is None
