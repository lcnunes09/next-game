"""
From a Nintendo daily-summaries reply to library entries, end to end.

A console paired only recently may have almost no play data (Nintendo appears
to record play time from about pairing onward and offer no history), so the first syncs often find
nothing. These tests pin what happens once Nintendo does return play data:
titles, names and minutes arrive, a repeated sync never doubles the minutes,
and a reply with no games is a clean zero rather than an error. Every value
is fake. The minutes asserted here check the parser, not what the app should
keep long term; the play days are the part worth keeping.
"""
import httpx
import respx

import platforms
from models import UserGame, UserGameSource
from services import nintendo, nintendo_sync
from tests.conftest import make_user


import pytest

pytestmark = pytest.mark.usefixtures("open_nintendo_calls")


def _day(date: str, played: list[tuple[str, str, int]] | None) -> dict:
    """One day of the reply. played: (application_id, title, minutes); None or
    an empty list is a day on which nothing was played."""
    games = [
        {
            "meta": {"applicationId": app_id, "title": title, "imageUri": {"large": f"https://img/{app_id}.png"}},
            "playingTime": minutes,
        }
        for app_id, title, minutes in (played or [])
    ]
    return {
        "date": date,
        "playingTime": sum(m for _, _, m in (played or [])),
        "players": [{"profile": {"playerId": "player-1"}, "playedGames": games}],
    }


def _sync_once(db, user, summaries: list[dict]) -> dict:
    """Run the reading and importing steps exactly as a sync does."""
    with respx.mock:
        respx.post(f"{nintendo.NA_API_BASE}/api/token").mock(
            return_value=httpx.Response(200, json={"access_token": "a", "id_token": "i"})
        )
        respx.get(f"{nintendo.MOON_API_BASE}{nintendo.OWNED_DEVICES_PATH}").mock(
            return_value=httpx.Response(200, json={"ownedDevices": [{"deviceId": "device-1"}]})
        )
        respx.get(f"{nintendo.MOON_API_BASE}{nintendo.DAILY_SUMMARIES_PATH}").mock(
            return_value=httpx.Response(200, json={"dailySummaries": summaries})
        )
        snapshot = nintendo.fetch_library("session-token", "na-1")
    return nintendo_sync.import_library(db, user, snapshot["titles"])


def _minutes_by_name(db) -> dict[str, int]:
    rows = (
        db.query(UserGame, UserGameSource)
        .join(UserGameSource, UserGameSource.user_game_id == UserGame.id)
        .filter(UserGameSource.platform == platforms.SWITCH)
        .all()
    )
    return {ug.game.name: src.playtime_minutes for ug, src in rows}


def test_a_day_with_several_games_imports_each_with_its_title_and_minutes(db):
    user = make_user(db)
    result = _sync_once(db, user, [
        _day("2026-12-24", [("app-1", "Quiet Orchard", 40), ("app-2", "Rocket Lanes", 25), ("app-3", "Moss Quest", 5)]),
    ])
    assert result["imported"] == 3 and result["failed"] == 0
    assert _minutes_by_name(db) == {"Quiet Orchard": 40, "Rocket Lanes": 25, "Moss Quest": 5}


def test_a_game_seen_on_a_later_day_adds_its_minutes_once(db):
    user = make_user(db)
    _sync_once(db, user, [
        _day("2026-12-23", [("app-1", "Quiet Orchard", 30)]),
        _day("2026-12-24", [("app-1", "Quiet Orchard", 45), ("app-2", "Rocket Lanes", 10)]),
    ])
    assert _minutes_by_name(db) == {"Quiet Orchard": 75, "Rocket Lanes": 10}


def test_syncing_the_same_reply_again_does_not_double_the_minutes(db):
    user = make_user(db)
    summaries = [
        _day("2026-12-23", [("app-1", "Quiet Orchard", 30)]),
        _day("2026-12-24", [("app-1", "Quiet Orchard", 45)]),
    ]
    _sync_once(db, user, summaries)
    _sync_once(db, user, summaries)
    assert _minutes_by_name(db) == {"Quiet Orchard": 75}
    assert db.query(UserGame).count() == 1


def test_a_later_sync_with_a_new_day_adds_only_that_day(db):
    user = make_user(db)
    first = [_day("2026-12-23", [("app-1", "Quiet Orchard", 30)])]
    _sync_once(db, user, first)
    _sync_once(db, user, first + [_day("2026-12-24", [("app-1", "Quiet Orchard", 20)])])
    assert _minutes_by_name(db) == {"Quiet Orchard": 50}


def test_a_reply_with_days_but_no_games_imports_nothing_and_does_not_fail(db):
    user = make_user(db)
    result = _sync_once(db, user, [_day("2026-12-24", None), _day("2026-12-23", [])])
    assert result["imported"] == 0 and result["failed"] == 0
    assert db.query(UserGame).count() == 0


def test_a_reply_with_no_days_at_all_imports_nothing_and_does_not_fail(db):
    user = make_user(db)
    result = _sync_once(db, user, [])
    assert result["imported"] == 0 and result["failed"] == 0


def test_the_days_a_game_was_played_are_kept(db):
    user = make_user(db)
    _sync_once(db, user, [
        _day("2026-12-23", [("app-1", "Quiet Orchard", 30)]),
        _day("2026-12-24", [("app-1", "Quiet Orchard", 45), ("app-2", "Rocket Lanes", 0)]),
    ])
    _sync_once(db, user, [_day("2026-12-23", [("app-1", "Quiet Orchard", 30)])])
    from models import SwitchPlayDay
    days = sorted(str(d.play_date) for d in db.query(SwitchPlayDay).all())
    assert days == ["2026-12-23", "2026-12-24"]
