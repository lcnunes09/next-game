"""Integration tests for Actively Playing & Auto-Pause APIs (see specs/active-status.md)."""
from datetime import datetime, timedelta, timezone

import pytest
from httpx import AsyncClient

from tests.conftest import make_game, make_user, make_user_game


@pytest.mark.asyncio
class TestActivityAndAutoPauseApi:
    async def test_profile_defaults_and_validation(self, client: AsyncClient, db):
        make_user(db)
        resp = await client.get("/api/profile")
        assert resp.status_code == 200
        data = resp.json()
        assert data["auto_pause_enabled"] is False
        assert data["auto_pause_months"] == 2
        assert data["auto_pause_require_other_game"] is True
        assert data["active_window_days"] == 7

        bad_months = await client.patch("/api/profile", json={"auto_pause_months": 0})
        assert bad_months.status_code == 422
        bad_days = await client.patch("/api/profile", json={"active_window_days": 91})
        assert bad_days.status_code == 422

    async def test_preview_enable_disable_and_library_flags(self, client: AsyncClient, db):
        now = datetime.now(timezone.utc)
        user = make_user(db)
        g_recent = make_game(db, steam_appid=601, name="Played This Week")
        g_stale = make_game(db, steam_appid=602, name="Stale Game")
        g_undated = make_game(db, steam_appid=603, name="Undated Game")
        g_hidden = make_game(db, steam_appid=604, name="Hidden Recent")

        ug_recent = make_user_game(db, user, g_recent, playtime_minutes=180, status="playing")
        ug_recent.last_played = now - timedelta(days=2)
        ug_stale = make_user_game(db, user, g_stale, playtime_minutes=180, status="playing")
        ug_stale.last_played = now - timedelta(days=90)
        ug_undated = make_user_game(db, user, g_undated, playtime_minutes=90, status="playing")
        ug_undated.last_played = None
        ug_hidden = make_user_game(db, user, g_hidden, playtime_minutes=60, status="playing", hidden=True)
        ug_hidden.last_played = now - timedelta(days=1)
        db.commit()

        # Preview before enabling does not modify rows.
        preview_resp = await client.get(
            "/api/profile/auto-pause-preview",
            params={"auto_pause_enabled": True, "auto_pause_months": 2, "auto_pause_require_other_game": True},
        )
        assert preview_resp.status_code == 200
        assert preview_resp.json() == {
            "would_pause": 1,
            "would_resume": 0,
            "skipped_no_date": 1,
            "active_count": 1,
            "has_recent_other_game": True,
        }
        db.refresh(ug_stale)
        assert ug_stale.status == "playing"

        # Enable auto-pause — applies immediately.
        patch_resp = await client.patch(
            "/api/profile",
            json={
                "auto_pause_enabled": True,
                "auto_pause_months": 2,
                "auto_pause_require_other_game": True,
                "active_window_days": 7,
            },
        )
        assert patch_resp.status_code == 200
        assert patch_resp.json()["auto_pause_enabled"] is True

        lib_resp = await client.get("/api/library")
        assert lib_resp.status_code == 200
        by_name = {item["game"]["name"]: item for item in lib_resp.json()}
        assert by_name["Played This Week"]["active"] is True
        assert by_name["Played This Week"]["status"] == "playing"
        assert by_name["Stale Game"]["active"] is False
        assert by_name["Stale Game"]["status"] == "paused"
        assert by_name["Stale Game"]["status_locked"] is False
        assert by_name["Undated Game"]["status"] == "playing"
        assert by_name["Undated Game"]["auto_pause_skipped_no_date"] is True

        # Hidden games are excluded from stats active_count.
        stats_resp = await client.get("/api/stats")
        assert stats_resp.status_code == 200
        stats = stats_resp.json()
        assert stats["active_count"] == 1
        assert stats["active_window_days"] == 7

        # Turning auto-pause off restores unlocked auto-paused rows.
        off_resp = await client.patch("/api/profile", json={"auto_pause_enabled": False})
        assert off_resp.status_code == 200
        db.refresh(ug_stale)
        assert ug_stale.status == "playing"

    async def test_recalculate_statuses_applies_auto_pause(self, client: AsyncClient, db):
        now = datetime.now(timezone.utc)
        user = make_user(db)
        g_recent = make_game(db, steam_appid=701, name="Active Now")
        g_stale = make_game(db, steam_appid=702, name="Old Unfinished")
        ug_recent = make_user_game(db, user, g_recent, playtime_minutes=60, status="playing")
        ug_recent.last_played = now - timedelta(days=1)
        ug_stale = make_user_game(db, user, g_stale, playtime_minutes=60, status="playing")
        ug_stale.last_played = now - timedelta(days=100)
        db.commit()

        await client.patch("/api/profile", json={"auto_pause_enabled": True, "auto_pause_months": 2})
        # Reset manually in DB to simulate an older row, then call recalculate.
        ug_stale.status = "playing"
        db.commit()

        recalc = await client.post("/api/library/recalculate-statuses")
        assert recalc.status_code == 200
        assert recalc.json()["updated"] == 1
        db.refresh(ug_stale)
        assert ug_stale.status == "paused"
