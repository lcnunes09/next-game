"""GET /api/library/sync-status: per-source status and library-scoped details counts."""
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest
from httpx import AsyncClient

import platforms
from models import UserGame
from services import sync_messages, sync_state
from tests.conftest import (
    DEFAULT_STEAM_ID, make_game, make_user, make_user_game, make_user_game_source, steam_account,
)

ORDER = ["steam", "xbox", "playstation", "switch"]


def _by_platform(body: dict) -> dict:
    return {s["platform"]: s for s in body["sources"]}


def _link(db, user, platform, **fields):
    account = sync_state.ensure_account(db, user, platform, f"{platform}-id")
    for key, value in fields.items():
        setattr(account, key, value)
    db.commit()
    return account


@pytest.mark.asyncio
class TestSources:
    async def test_one_source_per_platform_in_fixed_order(self, client: AsyncClient, db):
        make_user(db)
        body = (await client.get("/api/library/sync-status")).json()
        assert [s["platform"] for s in body["sources"]] == ORDER
        assert [s["label"] for s in body["sources"]] == [
            "Steam", "Xbox", "PlayStation", "Nintendo Switch",
        ]

    async def test_unlinked_platforms_are_not_connected(self, client: AsyncClient, db):
        make_user(db)
        sources = _by_platform((await client.get("/api/library/sync-status")).json())
        for platform in ("xbox", "playstation", "switch"):
            assert sources[platform]["linked"] is False
            assert sources[platform]["status"] == "not_connected"
            assert sources[platform]["game_count"] == 0
            assert sources[platform]["error_code"] is None

    async def test_synced_source_reports_count_and_time(self, client: AsyncClient, db):
        user = make_user(db)
        steam_account(db).last_sync_at = datetime.now(timezone.utc)
        make_user_game(db, user, make_game(db, steam_appid=1, name="A"))
        make_user_game(db, user, make_game(db, steam_appid=2, name="B"))
        db.commit()
        steam = _by_platform((await client.get("/api/library/sync-status")).json())["steam"]
        assert steam["status"] == "synced"
        assert steam["linked"] is True
        assert steam["game_count"] == 2
        assert steam["last_sync_at"] is not None
        assert steam["action"] is None

    async def test_syncing_source(self, client: AsyncClient, db):
        user = make_user(db)
        _link(db, user, "xbox", sync_started_at=datetime.now(timezone.utc))
        xbox = _by_platform((await client.get("/api/library/sync-status")).json())["xbox"]
        assert xbox["status"] == "syncing"

    async def test_game_counts_come_from_each_platforms_sources(self, client: AsyncClient, db):
        user = make_user(db)
        _link(db, user, platforms.PLAYSTATION, last_sync_at=datetime.now(timezone.utc))
        ug = make_user_game(db, user, make_game(db, steam_appid=None, name="PS Game"))
        make_user_game_source(db, ug, platforms.PS5)
        sources = _by_platform((await client.get("/api/library/sync-status")).json())
        assert sources["playstation"]["game_count"] == 1
        assert sources["xbox"]["game_count"] == 0

    async def test_private_steam_profile(self, client: AsyncClient, db):
        make_user(db)
        steam_account(db).sync_last_error = sync_messages.STEAM_PROFILE_PRIVATE
        db.commit()
        body = (await client.get("/api/library/sync-status")).json()
        steam = _by_platform(body)["steam"]
        assert steam["status"] == "needs_attention"
        assert steam["error_code"] == "steam_profile_private"
        assert steam["action"] == "retry"
        assert body["status"] == "error"

    async def test_steam_profile_not_found_gets_its_own_actionable_code(self, client: AsyncClient, db):
        make_user(db)
        steam_account(db).sync_last_error = sync_messages.STEAM_PROFILE_NOT_FOUND
        db.commit()
        steam = _by_platform((await client.get("/api/library/sync-status")).json())["steam"]
        assert steam["error_code"] == "steam_profile_not_found"
        assert steam["action"] == "retry"

    async def test_error_detail_never_carries_credentials(self, client: AsyncClient, db):
        user = make_user(db)
        _link(db, user, platforms.XBOX, sync_last_error="Xbox sync failed: https://h/p?access_token=TOPSECRET")
        xbox = _by_platform((await client.get("/api/library/sync-status")).json())["xbox"]
        assert "TOPSECRET" not in xbox["error_detail"]

    async def test_expired_token_needs_reconnect(self, client: AsyncClient, db):
        user = make_user(db)
        _link(db, user, platforms.XBOX,
              sync_last_error="The Xbox authorisation is no longer valid. Link the account again.")
        xbox = _by_platform((await client.get("/api/library/sync-status")).json())["xbox"]
        assert xbox["status"] == "needs_attention"
        assert xbox["error_code"] == "token_expired"
        assert xbox["action"] == "reconnect"
        assert xbox["error_detail"]

    async def test_other_failure_offers_retry(self, client: AsyncClient, db):
        user = make_user(db)
        _link(db, user, platforms.XBOX, sync_last_error="Xbox sync failed: boom")
        xbox = _by_platform((await client.get("/api/library/sync-status")).json())["xbox"]
        assert xbox["error_code"] == "sync_failed"
        assert xbox["action"] == "retry"

    async def test_linked_but_never_synced_is_not_silent(self, client: AsyncClient, db):
        user = make_user(db)
        _link(db, user, platforms.SWITCH)
        switch = _by_platform((await client.get("/api/library/sync-status")).json())["switch"]
        assert switch["status"] == "needs_attention"
        assert switch["error_code"] == "not_synced_yet"
        assert switch["action"] == "retry"

    async def test_legacy_fields_unchanged(self, client: AsyncClient, db):
        user = make_user(db)
        steam_account(db).last_sync_at = datetime.now(timezone.utc)
        make_user_game(db, user, make_game(db))
        db.commit()
        body = (await client.get("/api/library/sync-status")).json()
        assert body["status"] == "complete"
        assert body["game_count"] == 1
        assert body["last_sync_at"]


@pytest.mark.asyncio
class TestDetails:
    async def test_counts_only_the_signed_in_library(self, client: AsyncClient, db):
        user = make_user(db)
        other = make_user(db, steam_id="76561198000000002", name="Other")
        now = datetime.now(timezone.utc)
        done = make_game(db, steam_appid=1, name="A", igdb_enriched_at=now, hltb_enriched_at=now)
        igdb_only = make_game(db, steam_appid=2, name="B", igdb_enriched_at=now, hltb_enriched_at=None)
        pending = make_game(db, steam_appid=3, name="C", igdb_enriched_at=None)
        for g in (done, igdb_only, pending):
            make_user_game(db, user, g)
        for i in range(4):  # another user's games must not be counted
            make_user_game(db, other, make_game(db, steam_appid=100 + i, name=f"O{i}", igdb_enriched_at=None))
        details = (await client.get("/api/library/sync-status")).json()["details"]
        assert details["total_games"] == 3
        assert details["details_done"] == 1
        assert details["hltb_done"] == 1
        assert details["state"] == "running"
        assert details["blocked_reason"] is None

    async def test_done_when_everything_loaded(self, client: AsyncClient, db):
        user = make_user(db)
        now = datetime.now(timezone.utc)
        make_user_game(db, user, make_game(db, igdb_enriched_at=now, hltb_enriched_at=now))
        details = (await client.get("/api/library/sync-status")).json()["details"]
        assert details["state"] == "done"
        assert details["details_done"] == details["total_games"] == 1
        assert details["last_progress_at"] is not None

    async def test_idle_for_an_empty_library(self, client: AsyncClient, db):
        make_user(db)
        details = (await client.get("/api/library/sync-status")).json()["details"]
        assert details["state"] == "idle"
        assert details["total_games"] == 0

    async def test_blocked_when_no_progress_for_a_long_time(self, client: AsyncClient, db):
        user = make_user(db)
        old = datetime.now(timezone.utc) - sync_state_blocked_after() - timedelta(minutes=1)
        make_user_game(db, user, make_game(db, steam_appid=1, name="A", igdb_enriched_at=old, hltb_enriched_at=old))
        make_user_game(db, user, make_game(db, steam_appid=2, name="B", igdb_enriched_at=None))
        details = (await client.get("/api/library/sync-status")).json()["details"]
        assert details["state"] == "blocked"
        assert details["blocked_reason"] == "no_progress"

    async def test_recent_progress_is_running(self, client: AsyncClient, db):
        user = make_user(db)
        recent = datetime.now(timezone.utc) - timedelta(minutes=1)
        make_user_game(db, user, make_game(db, steam_appid=1, name="A", igdb_enriched_at=recent, hltb_enriched_at=recent))
        make_user_game(db, user, make_game(db, steam_appid=2, name="B", igdb_enriched_at=None))
        details = (await client.get("/api/library/sync-status")).json()["details"]
        assert details["state"] == "running"


def sync_state_blocked_after() -> timedelta:
    from services.sync_status import DETAILS_BLOCKED_AFTER
    return DETAILS_BLOCKED_AFTER


@pytest.mark.asyncio
class TestEmptySteamResult:
    async def _run(self, db, games, visibility, *, existing_games=False, synced_before=False):
        from api.library import _sync_library_bg

        user = make_user(db)
        if existing_games:
            make_user_game(db, user, make_game(db, steam_appid=11, name="Existing"))
        if synced_before:
            steam_account(db).last_sync_at = datetime.now(timezone.utc)
            db.commit()
        profile = {"personaname": "T", "communityvisibilitystate": visibility}
        with patch("api.steam.fetch_player_summary", AsyncMock(return_value=profile)), \
             patch("api.steam.fetch_owned_games", AsyncMock(return_value=games)), \
             patch("api.steam.upsert_user", return_value=user), \
             patch("database.SessionLocal", return_value=db), \
             patch("api.library._enrich_batch", AsyncMock()):
            await _sync_library_bg(DEFAULT_STEAM_ID)
        db.expire_all()
        return steam_account(db)

    @pytest.mark.parametrize("visibility", [1, 3])
    async def test_empty_result_on_a_never_synced_account_is_private_whatever_the_visibility(self, db, visibility):
        account = await self._run(db, [], visibility)
        assert account.sync_last_error == sync_messages.STEAM_PROFILE_PRIVATE
        assert account.last_sync_at is None

    async def test_empty_result_with_no_local_games_is_private_even_after_a_sync(self, db):
        account = await self._run(db, [], 3, synced_before=True)
        assert account.sync_last_error == sync_messages.STEAM_PROFILE_PRIVATE

    async def test_empty_result_with_existing_games_is_not_an_error(self, db):
        account = await self._run(db, [], 3, existing_games=True, synced_before=True)
        assert account.sync_last_error is None
        assert db.query(UserGame).count() == 1

    async def test_non_empty_result_is_a_success(self, db):
        games = [{"appid": 5, "name": "G", "playtime_forever": 0}]
        with patch("api.steam.fetch_achievements", AsyncMock(return_value=None)), \
             patch("api.steam.upsert_game", return_value=make_game(db, steam_appid=5, name="G")), \
             patch("api.steam.upsert_user_game", AsyncMock()):
            account = await self._run(db, games, 3)
        assert account.sync_last_error is None
        assert account.last_sync_at is not None


def test_blocked_waits_longer_than_the_hourly_details_jobs():
    # The jobs run hourly; blocking sooner reports a normal wait as a stall.
    assert sync_state_blocked_after() >= timedelta(hours=2)


@pytest.mark.asyncio
class TestGameDetailsState:
    """Each library row says whether its details are still loading, so a card can hold their space."""

    async def _states(self, client: AsyncClient) -> dict[str, str]:
        rows = (await client.get("/api/library")).json()
        return {row["game"]["name"]: row["details_state"] for row in rows}

    async def test_pending_until_both_lookups_were_attempted(self, client: AsyncClient, db):
        user = make_user(db)
        now = datetime.now(timezone.utc)
        make_user_game(db, user, make_game(db, steam_appid=1, name="Neither", igdb_enriched_at=None))
        make_user_game(db, user, make_game(db, steam_appid=2, name="Genres only", igdb_enriched_at=now))
        make_user_game(
            db, user, make_game(db, steam_appid=3, name="Times only", igdb_enriched_at=None, hltb_enriched_at=now),
        )
        states = await self._states(client)
        assert states == {"Neither": "pending", "Genres only": "pending", "Times only": "pending"}

    async def test_ready_once_both_lookups_were_attempted_and_found_something(self, client: AsyncClient, db):
        user = make_user(db)
        now = datetime.now(timezone.utc)
        make_user_game(db, user, make_game(db, steam_appid=1, name="Both", igdb_enriched_at=now, hltb_enriched_at=now))
        no_genres = make_game(
            db, steam_appid=2, name="Times only found", igdb_enriched_at=now, hltb_enriched_at=now, hltb_main=12.0,
        )
        no_genres.genres = []
        make_user_game(db, user, no_genres)
        db.commit()
        states = await self._states(client)
        assert states == {"Both": "ready", "Times only found": "ready"}

    async def test_unavailable_when_both_lookups_found_nothing(self, client: AsyncClient, db):
        user = make_user(db)
        now = datetime.now(timezone.utc)
        game = make_game(db, steam_appid=1, name="Unknown", igdb_enriched_at=now, hltb_enriched_at=now)
        game.genres = []
        make_user_game(db, user, game)
        db.commit()
        assert await self._states(client) == {"Unknown": "unavailable"}

    async def test_single_game_row_carries_the_state(self, client: AsyncClient, db):
        user = make_user(db)
        game = make_game(db, steam_appid=1, name="A", igdb_enriched_at=None)
        make_user_game(db, user, game)
        row = (await client.get(f"/api/library/game/{game.id}")).json()
        assert row["details_state"] == "pending"

    async def test_rows_not_pending_match_the_details_done_count(self, client: AsyncClient, db):
        user = make_user(db)
        now = datetime.now(timezone.utc)
        make_user_game(db, user, make_game(db, steam_appid=1, name="A", igdb_enriched_at=now, hltb_enriched_at=now))
        make_user_game(db, user, make_game(db, steam_appid=2, name="B", igdb_enriched_at=None))
        unknown = make_game(db, steam_appid=3, name="C", igdb_enriched_at=now, hltb_enriched_at=now)
        unknown.genres = []
        make_user_game(db, user, unknown)
        db.commit()
        states = await self._states(client)
        details = (await client.get("/api/library/sync-status")).json()["details"]
        assert sum(1 for s in states.values() if s != "pending") == details["details_done"] == 2
