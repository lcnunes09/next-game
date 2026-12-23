"""Time-window questions are answered from dates and Steam's two-week figure,
never by the model (QA report, flaw: "last week" claims the dates contradict)."""
import pytest

from tests.chat.support import FakeOllama, ask, seed_library
from tests.conftest import make_user

pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize("message", [
    "How many hours did I play in the last two weeks?",
    "What did I play last week?",
    "Which games did I play last month?",
])
async def test_a_window_question_is_answered_without_the_model(client, db, message):
    seed_library(db, make_user(db))
    fake = FakeOllama("You played 7777 hours last week.")
    response = await ask(client, message, fake)
    assert response.status_code == 200
    assert fake.calls == []
    assert response.json()["source"] == "direct"
    assert "7777" not in response.json()["response"]


async def test_the_answer_content_matches_the_data(client, db):
    from datetime import datetime, timedelta
    from models import UserGame

    seed_library(db, make_user(db))
    row = db.query(UserGame).first()
    row.last_played = datetime.utcnow() - timedelta(days=1)
    db.commit()
    response = await ask(client, "What did I play last week?", FakeOllama("unused"))
    assert row.game.name in response.json()["response"]
    assert "not hours per week" in response.json()["response"]
