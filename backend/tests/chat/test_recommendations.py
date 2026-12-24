"""A recommendation never names a game the player already finished or dropped
(QA report, X5). The candidates are chosen from the rows, and a sentence that
names any other library game is removed."""
import pytest

from tests.chat.support import PLAY_ASKED, FakeOllama, ask, seed_library
from tests.conftest import make_user

pytestmark = pytest.mark.asyncio

QUESTIONS = ["Which games should I play next?", "Recommend something to play", "What should I play tonight?"]


@pytest.mark.parametrize("question", QUESTIONS)
async def test_the_candidates_never_include_played_or_abandoned_games(client, db, question):
    truth = seed_library(db, make_user(db), n=12)
    fake = FakeOllama("ok")
    await ask(client, question, fake, history=PLAY_ASKED)
    block = fake.last_user_content.split("Games you could pick next")[1].split("\n\n")[0]
    for game in truth.games:
        if game["status"] in ("played", "abandoned"):
            assert game["name"] not in block
        elif game["status"] in ("backlog", "paused", "playing"):
            assert game["name"] in block


async def test_a_suggestion_of_a_played_game_is_removed(client, db):
    truth = seed_library(db, make_user(db), n=12)
    played = next(g["name"] for g in truth.games if g["status"] == "played")
    response = await ask(client, "Which games should I play next?", FakeOllama(f"Try {played}, it is great."), history=PLAY_ASKED)
    assert played not in response.json()["response"]


async def test_a_suggestion_from_the_candidates_survives(client, db):
    truth = seed_library(db, make_user(db), n=12)
    backlog = next(g["name"] for g in truth.games if g["status"] == "backlog")
    response = await ask(client, "Which games should I play next?", FakeOllama(f"You could start {backlog}."), history=PLAY_ASKED)
    assert backlog in response.json()["response"]


from models import UserGame  # noqa: E402


def _names(truth, *statuses):
    return [g["name"] for g in truth.games if g["status"] in statuses]


async def test_a_scoped_recommendation_stays_inside_the_scope_and_status(client, db):
    truth = seed_library(db, make_user(db), n=12)
    genre = "Role-playing (RPG)"
    played_in_genre = [g["name"] for g in truth.games if genre in g["genres"] and g["status"] in ("played", "abandoned")]
    fake = FakeOllama("ok")
    await ask(client, "Recommend an RPG for me", fake)
    block = fake.last_user_content.split("Games you could pick next")[1].split("\n\n")[0]
    assert all(name not in block for name in played_in_genre)
    unfinished_other = [g["name"] for g in truth.games if genre not in g["genres"] and g["status"] in ("backlog", "paused", "playing")]
    assert all(name not in block for name in unfinished_other)


async def test_a_good_sentence_survives_a_bad_one_by_falling_back_to_the_candidates(client, db):
    truth = seed_library(db, make_user(db), n=12)
    backlog = _names(truth, "backlog")[0]
    played = _names(truth, "played")[0]
    reply = f"Try {backlog}. Also {played} is great. Enjoy!"
    response = await ask(client, "Which games should I play next?", FakeOllama(reply), history=PLAY_ASKED)
    text = response.json()["response"]
    assert played not in text and backlog in text


async def test_nothing_unfinished_skips_the_model(client, db):
    user = make_user(db)
    truth = seed_library(db, user, n=12)
    for row in db.query(UserGame).all():
        row.status = "played"
    db.commit()
    fake = FakeOllama("unused")
    response = await ask(client, "Which games should I play next?", fake, history=PLAY_ASKED)
    assert fake.calls == []
    assert response.json()["response"] == "Nothing unfinished in your library right now."


async def test_a_hidden_game_is_never_a_candidate(client, db):
    truth = seed_library(db, make_user(db), n=12)
    hidden_name = _names(truth, "backlog")[0]
    row = db.query(UserGame).join(UserGame.game).filter_by(name=hidden_name).first()
    row.hidden = True
    db.commit()
    fake = FakeOllama("ok")
    await ask(client, "Which games should I play next?", fake, history=PLAY_ASKED)
    assert hidden_name not in fake.last_user_content.split("Games you could pick next")[1].split("\n\n")[0]


async def test_the_block_shows_ten_but_every_valid_game_may_be_named(client, db):
    truth = seed_library(db, make_user(db), n=40)
    candidates = sorted(_names(truth, "backlog", "paused", "playing"))
    beyond = candidates[-1]
    fake = FakeOllama(f"You could start {beyond}.")
    response = await ask(client, "Which games should I play next?", fake, history=PLAY_ASKED)
    block = fake.last_user_content.split("Games you could pick next")[1].split("\n\n")[0]
    assert beyond not in block and "more not shown" in block
    assert beyond in response.json()["response"]
