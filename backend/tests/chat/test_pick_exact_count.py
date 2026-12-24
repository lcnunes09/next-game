"""The chat asks the ranker for exactly the number of picks it needs
(specs/grounded-chat-picks.md, "Exact count from the ranker").

Before, the chat asked for several times too many games and cut the list
itself, which made its ranking differ from the Discover tab's for the same
count. Now the ranker is told which games to leave out and is asked for the
number still missing; only when a late check rejects a game is it asked
again, for just the gap.
"""
from unittest.mock import patch

import pytest

from models import Game
from tests.chat.support import ALREADY_SAID, FakeOllama, ask, seed_library
from tests.chat.test_gift_picks import GIFT_QUESTION, _catalog, _names
from tests.conftest import make_user

pytestmark = pytest.mark.asyncio


class RecordingRanker:
    """A stand-in for the Discover ranker that records every request and
    honours the exclusion list, like the real one."""

    def __init__(self, games):
        self.games = games
        self.calls: list[tuple[int, frozenset]] = []

    def __call__(self, user, db, n, exclude_game_ids=frozenset()):
        self.calls.append((n, frozenset(exclude_game_ids)))
        rows = [{"game_id": g.id, "name": g.name} for g in self.games if g.id not in exclude_game_ids]
        return rows[:n]


async def _ask(client, ranker, message=GIFT_QUESTION, history=None):
    fake = FakeOllama("MODEL SHOULD NOT BE USED")
    with patch("services.chat_picks.discover_candidates", side_effect=ranker):
        response = await ask(client, message, fake, history=ALREADY_SAID if history is None else history)
    assert response.status_code == 200 and fake.calls == []
    return response.json()["response"]


async def test_the_ranker_is_asked_for_exactly_the_count_wanted(client, db):
    seed_library(db, make_user(db), n=12)
    ranker = RecordingRanker(_catalog(db))
    text = await _ask(client, ranker)
    assert len(_names(text)) == 5
    assert [n for n, _ in ranker.calls] == [5]


async def test_a_follow_up_asks_for_the_gap_and_excludes_what_was_shown(client, db):
    seed_library(db, make_user(db), n=12)
    catalog = _catalog(db)
    ranker = RecordingRanker(catalog)
    first = await _ask(client, ranker)
    history = [{"role": "user", "content": GIFT_QUESTION}, {"role": "assistant", "content": first}]
    ranker.calls.clear()
    second = await _ask(client, ranker, "give me 3 more", history)
    assert len(_names(second)) == 3
    assert not set(_names(second)) & set(_names(first))
    assert [n for n, _ in ranker.calls] == [3]
    shown_ids = {g.id for g in catalog if g.name in _names(first)}
    assert shown_ids <= ranker.calls[0][1]


async def test_a_rejected_game_is_replaced_by_asking_only_for_the_gap(client, db):
    """The late owned-title check rejects a game the ranker still returned
    (the catalog holds one title under two rows). The chat asks again for one
    game, with that one excluded, instead of fetching extra up front."""
    user = make_user(db)
    seed_library(db, user, n=12)
    owned_name = db.query(Game).filter(Game.name.like("%")).first().name
    twin = Game(name=owned_name, steam_appid=9991)
    db.add(twin)
    db.commit()
    ranker = RecordingRanker([twin] + _catalog(db))
    text = await _ask(client, ranker)
    assert len(_names(text)) == 5 and owned_name not in _names(text)
    assert [n for n, _ in ranker.calls] == [5, 1]
    assert twin.id in ranker.calls[1][1]


async def test_the_refill_stops_when_the_ranker_has_nothing_new(client, db):
    seed_library(db, make_user(db), n=12)
    ranker = RecordingRanker(_catalog(db)[:2])
    text = await _ask(client, ranker)
    assert len(_names(text)) == 2
    assert "only found 2" in text
    assert [n for n, _ in ranker.calls] == [5]  # fewer than asked means the pool is exhausted
