"""
The HowLongToBeat routes when the site does not answer or the call rules hold a search back.
"""
from unittest.mock import AsyncMock, patch

import pytest
from httpx import AsyncClient

from api.hltb import HltbUnavailable
from services import call_policy
from tests.conftest import make_game, make_user

pytestmark = pytest.mark.asyncio


def _held(reason):
    return call_policy.HeldBack(call_policy.CallBlocked("hltb", reason))


async def test_enrich_answers_502_when_the_site_does_not_answer(client: AsyncClient, db):
    make_game(db, name="Hades", steam_appid=1145360)
    with patch("api.hltb.enrich_game_hltb", new=AsyncMock(side_effect=HltbUnavailable("down"))):
        response = await client.post("/internal/hltb/enrich/1145360")
    assert response.status_code == 502


async def test_enrich_answers_503_when_the_search_is_held_back(client: AsyncClient, db):
    make_game(db, name="Hades", steam_appid=1145360)
    with patch("api.hltb.enrich_game_hltb", new=AsyncMock(side_effect=_held(call_policy.PAUSED))):
        response = await client.post("/internal/hltb/enrich/1145360")
    assert response.status_code == 503


async def test_enrich_all_keeps_what_it_gathered_when_the_site_stops_answering(client: AsyncClient, db):
    for appid in (1, 2, 3):
        make_game(db, name=f"Game {appid}", steam_appid=appid, hltb_enriched_at=None)
    outcomes = [True, HltbUnavailable("down"), True]

    async def fake(game, _db, lane=None):
        outcome = outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    with patch("api.hltb.enrich_game_hltb", new=fake):
        response = await client.post("/internal/hltb/enrich-all")
    assert response.status_code == 200
    assert response.json()["enriched"] == 1


async def test_manual_match_answers_502_when_the_site_does_not_answer(client: AsyncClient, db):
    make_user(db)
    game = make_game(db, name="Hades", steam_appid=None)
    with patch("api.hltb.apply_manual_hltb_match", new=AsyncMock(side_effect=HltbUnavailable("down"))):
        response = await client.post(
            f"/api/catalog/manual-hltb-match/{game.id}", json={"url": "https://howlongtobeat.com/game/1"}
        )
    assert response.status_code == 502


async def test_manual_match_says_when_the_service_is_resting(client: AsyncClient, db):
    make_user(db)
    game = make_game(db, name="Hades", steam_appid=None)
    with patch("api.hltb.apply_manual_hltb_match", new=AsyncMock(side_effect=_held(call_policy.DAILY_CAP))):
        response = await client.post(
            f"/api/catalog/manual-hltb-match/{game.id}", json={"url": "https://howlongtobeat.com/game/1"}
        )
    assert response.status_code == 503
    assert "resting" in response.json()["detail"]
