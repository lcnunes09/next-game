"""GET /api/library/sync-status: per-source status and library-scoped details counts."""
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest
from httpx import AsyncClient

import platforms
from services import sync_state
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
        steam_account(db).sync_last_error = sync_state.STEAM_PROFILE_PRIVATE_MESSAGE
        db.commit()
        body = (await client.get("/api/library/sync-status")).json()
        steam = _by_platform(body)["steam"]
        assert steam["status"] == "needs_attention"
        assert steam["error_code"] == "steam_profile_private"
        assert steam["action"] == "retry"
        assert body["status"] == "error"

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
class TestPrivateProfileSync:
    async def _run(self, db, games, visibility):
        from api.library import _sync_library_bg

        user = make_user(db)
        profile = {"personaname": "T", "communityvisibilitystate": visibility}
        with patch("api.steam.fetch_player_summary", AsyncMock(return_value=profile)), \
             patch("api.steam.fetch_owned_games", AsyncMock(return_value=games)), \
             patch("api.steam.upsert_user", return_value=user), \
             patch("database.SessionLocal", return_value=db), \
             patch("api.library._enrich_batch", AsyncMock()):
            await _sync_library_bg(DEFAULT_STEAM_ID)
        return user

    async def test_empty_library_on_a_private_profile_is_an_error(self, db):
        await self._run(db, [], visibility=1)
        db.expire_all()
        account = steam_account(db)
        assert account.sync_last_error == sync_state.STEAM_PROFILE_PRIVATE_MESSAGE
        assert account.last_sync_at is None

    async def test_empty_library_on_a_public_profile_is_a_normal_success(self, db):
        await self._run(db, [], visibility=3)
        db.expire_all()
        account = steam_account(db)
        assert account.sync_last_error is None
        assert account.last_sync_at is not None
