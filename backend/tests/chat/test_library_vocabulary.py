"""Words from the player's own library filter only where a filter is meant
(specs/chat-visible-grounding.md, phase 2), checked through the endpoint."""
import pytest

from models import Game
from tests.chat.support import FakeOllama, ask, seed_library
from tests.conftest import make_user

pytestmark = pytest.mark.asyncio


def _tag_first_game(db, tags):
    game = db.query(Game).order_by(Game.id).first()
    game.steam_tags = tags
    db.commit()
    return game.name


async def test_a_library_only_tag_filters_the_library(client, db):
    seed_library(db, make_user(db), n=12)
    name = _tag_first_game(db, ["Cyberpunk"])
    fake = FakeOllama("ok")
    await ask(client, "Which of my cyberpunk games are in my backlog?", fake)
    assert "Games matching 'cyberpunk'" in fake.last_user_content
    assert name in fake.last_user_content


@pytest.mark.parametrize("message", [
    "Something relaxing to play tonight, what should I pick?",
    "A good game for a space trip, what do you suggest?",
])
async def test_everyday_words_do_not_filter(client, db, message):
    seed_library(db, make_user(db), n=12)
    _tag_first_game(db, ["Relaxing", "Space"])
    fake = FakeOllama("ok")
    await ask(client, message, fake)
    assert "Games matching" not in fake.last_user_content


async def test_a_series_or_developer_is_still_not_a_filter(client, db):
    seed_library(db, make_user(db), n=12)
    _tag_first_game(db, ["War"])
    fake = FakeOllama("ok")
    await ask(client, "How many Warhammer games do I own?", fake)
    assert "Games matching 'war'" not in fake.last_user_content
