"""Follow-up wording that must not be read as a request for more picks.

Found in the final check of the picks change: right after a picks list, a
message that only starts like a follow-up ("show me more of my backlog", "you
are right about Hades") is a new question for the model, not "refill the list".
"""
import pytest

from services.chat_picks import NOT_OWNED_LABEL, detect_pick_request
from tests.chat.support import seed_library
from tests.conftest import make_user

HISTORY = [
    {"role": "user", "content": "what are the top 5 games to gift me?"},
    {"role": "assistant", "content": "\n".join(f"{i}. Pick {n} ({NOT_OWNED_LABEL}): reason." for i, n in enumerate("ABCDE", 1))},
]

NEW_QUESTIONS = [
    "show me more of my backlog",
    "more RPGs from my library",
    "give me more details on Hades",
    "keep going with my backlog review",
    "the rest of my RPGs?",
    "that's only 3 hours?",
    "you are right about Hades",
    "I have Hades in my backlog, should I start it?",
]
FOLLOW_UPS = [
    "more", "more please", "give me 3 more", "show me more games", "another 2", "another one",
    "keep going", "the rest", "you're right", "you are right.", "that's only 3 games",
    "i asked 5, you shared 3", "complete the list",
]


@pytest.fixture
def rows(db):
    user = make_user(db)
    seed_library(db, user, n=6)
    from models import UserGame
    ugs = db.query(UserGame).filter(UserGame.user_id == user.id).all()
    ugs[0].game.name = "Hades"
    db.commit()
    return ugs


@pytest.mark.parametrize("message", NEW_QUESTIONS)
def test_a_new_question_is_not_a_pick_follow_up(message, rows):
    assert detect_pick_request(message, HISTORY, rows) is None


@pytest.mark.parametrize("message", FOLLOW_UPS)
def test_a_plain_follow_up_still_asks_for_picks(message, rows):
    assert detect_pick_request(message, HISTORY, rows) is not None


def test_naming_an_owned_game_still_refills_the_list(rows):
    assert detect_pick_request("i already have Hades", HISTORY, rows) is not None
