"""Unit tests for services.activity and daily auto-pause task (see specs/active-status.md)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from models import UserProfile
from services.activity import (
    ActivitySettings,
    apply_auto_pause,
    has_recent_game,
    is_active,
    is_skipped_no_date,
    preview_auto_pause,
    should_auto_pause,
)
from tests.conftest import make_game, make_user, make_user_game


class TestIsActive:
    def test_returns_false_for_missing_date(self):
        assert is_active(None) is False

    def test_matches_inside_and_on_window_boundary(self):
        now = datetime(2026, 12, 29, 12, 0, tzinfo=timezone.utc)
        assert is_active(now - timedelta(days=2), window_days=7, now=now) is True
        assert is_active(now - timedelta(days=7), window_days=7, now=now) is True
        assert is_active(now - timedelta(days=7, seconds=1), window_days=7, now=now) is False

    def test_handles_naive_utc_timestamps(self):
        now = datetime(2026, 12, 29, 12, 0, tzinfo=timezone.utc)
        naive_recent = datetime(2026, 12, 27, 12, 0)
        naive_old = datetime(2026, 12, 10, 12, 0)
        assert is_active(naive_recent, window_days=7, now=now) is True
        assert is_active(naive_old, window_days=7, now=now) is False

    def test_respects_custom_window_days(self):
        now = datetime(2026, 12, 29, 12, 0, tzinfo=timezone.utc)
        ten_days_ago = now - timedelta(days=10)
        assert is_active(ten_days_ago, window_days=7, now=now) is False
        assert is_active(ten_days_ago, window_days=14, now=now) is True


class TestAutoPauseRules:
    def test_disabled_by_default_changes_nothing_for_playing(self, db):
        now = datetime(2026, 12, 29, 12, 0, tzinfo=timezone.utc)
        user = make_user(db)
        stale_game = make_game(db, steam_appid=101, name="Stale Game")
        recent_game = make_game(db, steam_appid=102, name="Recent Game")
        ug_stale = make_user_game(db, user, stale_game, playtime_minutes=120, status="playing")
        ug_stale.last_played = now - timedelta(days=90)
        ug_recent = make_user_game(db, user, recent_game, playtime_minutes=60, status="playing")
        ug_recent.last_played = now - timedelta(days=2)
        db.commit()

        result = apply_auto_pause(db, user.id, settings=ActivitySettings(auto_pause_enabled=False), now=now)
        db.refresh(ug_stale)
        assert result == {"paused": 0, "resumed": 0, "skipped_no_date": 0}
        assert ug_stale.status == "playing"

    def test_pauses_stale_unlocked_playing_when_another_recent_game_exists(self, db):
        now = datetime(2026, 12, 29, 12, 0, tzinfo=timezone.utc)
        user = make_user(db)
        g_stale = make_game(db, steam_appid=201, name="Stale")
        g_recent = make_game(db, steam_appid=202, name="Recent")
        g_locked = make_game(db, steam_appid=203, name="Locked Playing")
        g_hidden = make_game(db, steam_appid=204, name="Hidden Playing")
        g_undated = make_game(db, steam_appid=205, name="Undated Playing")

        ug_stale = make_user_game(db, user, g_stale, playtime_minutes=200, status="playing")
        ug_stale.last_played = now - timedelta(days=75)
        ug_recent = make_user_game(db, user, g_recent, playtime_minutes=100, status="playing")
        ug_recent.last_played = now - timedelta(days=10)
        ug_locked = make_user_game(db, user, g_locked, playtime_minutes=90, status="playing", status_locked=True)
        ug_locked.last_played = now - timedelta(days=120)
        ug_hidden = make_user_game(db, user, g_hidden, playtime_minutes=90, status="playing", hidden=True)
        ug_hidden.last_played = now - timedelta(days=120)
        ug_undated = make_user_game(db, user, g_undated, playtime_minutes=90, status="playing")
        ug_undated.last_played = None
        db.commit()

        cfg = ActivitySettings(auto_pause_enabled=True, auto_pause_months=2, auto_pause_require_other_game=True)
        preview = preview_auto_pause(db, user.id, settings=cfg, now=now)
        assert preview == {
            "would_pause": 1,
            "would_resume": 0,
            "skipped_no_date": 1,
            "active_count": 0,
            "has_recent_other_game": True,
        }
        # Preview is read-only.
        db.refresh(ug_stale)
        assert ug_stale.status == "playing"

        result = apply_auto_pause(db, user.id, settings=cfg, now=now)
        assert result == {"paused": 1, "resumed": 0, "skipped_no_date": 1}

        for row in (ug_stale, ug_recent, ug_locked, ug_hidden, ug_undated):
            db.refresh(row)
        assert ug_stale.status == "paused"
        assert ug_stale.status_locked is False
        assert ug_recent.status == "playing"
        assert ug_locked.status == "playing"
        assert ug_hidden.status == "playing"
        assert ug_undated.status == "playing"
        assert is_skipped_no_date(ug_undated, cfg) is True
        assert is_skipped_no_date(ug_locked, cfg) is False

    def test_require_other_game_prevents_pausing_during_gaming_hiatus(self, db):
        now = datetime(2026, 12, 29, 12, 0, tzinfo=timezone.utc)
        user = make_user(db)
        g1 = make_game(db, steam_appid=301, name="Only Stale")
        ug1 = make_user_game(db, user, g1, playtime_minutes=120, status="playing")
        ug1.last_played = now - timedelta(days=90)
        db.commit()

        cfg_guard = ActivitySettings(auto_pause_enabled=True, auto_pause_months=2, auto_pause_require_other_game=True)
        assert has_recent_game([ug1], months=2, now=now) is False
        assert should_auto_pause(ug1, settings=cfg_guard, has_other_recent=False, now=now) is False
        assert apply_auto_pause(db, user.id, settings=cfg_guard, now=now)["paused"] == 0

        cfg_no_guard = ActivitySettings(auto_pause_enabled=True, auto_pause_months=2, auto_pause_require_other_game=False)
        assert apply_auto_pause(db, user.id, settings=cfg_no_guard, now=now)["paused"] == 1
        db.refresh(ug1)
        assert ug1.status == "paused"

    def test_resumes_unlocked_paused_game_on_recent_play_or_when_disabled(self, db):
        now = datetime(2026, 12, 29, 12, 0, tzinfo=timezone.utc)
        user = make_user(db)
        g_auto = make_game(db, steam_appid=401, name="Auto Paused")
        g_manual = make_game(db, steam_appid=402, name="Manual Paused")
        g_active = make_game(db, steam_appid=403, name="Other Recent")

        ug_auto = make_user_game(db, user, g_auto, playtime_minutes=120, status="paused", status_locked=False)
        ug_auto.last_played = now - timedelta(days=3)
        ug_manual = make_user_game(db, user, g_manual, playtime_minutes=120, status="paused", status_locked=True)
        ug_manual.last_played = now - timedelta(days=3)
        ug_active = make_user_game(db, user, g_active, playtime_minutes=60, status="playing")
        ug_active.last_played = now - timedelta(days=1)
        db.commit()

        cfg = ActivitySettings(auto_pause_enabled=True, auto_pause_months=2, auto_pause_require_other_game=True)
        res = apply_auto_pause(db, user.id, settings=cfg, now=now)
        db.refresh(ug_auto)
        db.refresh(ug_manual)
        assert res["resumed"] == 1
        assert ug_auto.status == "playing"
        assert ug_manual.status == "paused"

        # Disabling auto-pause restores stale unlocked paused rows, never locked ones.
        ug_auto.status = "paused"
        ug_auto.last_played = now - timedelta(days=120)
        db.commit()
        res_off = apply_auto_pause(db, user.id, settings=ActivitySettings(auto_pause_enabled=False), now=now)
        db.refresh(ug_auto)
        db.refresh(ug_manual)
        assert res_off["resumed"] == 1
        assert ug_auto.status == "playing"
        assert ug_manual.status == "paused"


def test_run_daily_auto_pause_updates_enabled_users_only(db):
    from services.activity import run_daily_auto_pause

    now = datetime.now(timezone.utc)
    u_on = make_user(db, steam_id="76561198000000111")
    u_off = make_user(db, steam_id="76561198000000222")
    db.add(UserProfile(user_id=u_on.id, auto_pause_enabled=True, auto_pause_months=2, auto_pause_require_other_game=True))
    db.add(UserProfile(user_id=u_off.id, auto_pause_enabled=False, auto_pause_months=2, auto_pause_require_other_game=True))

    g1 = make_game(db, steam_appid=501, name="Stale On")
    g2 = make_game(db, steam_appid=502, name="Recent On")
    g3 = make_game(db, steam_appid=503, name="Stale Off")
    g4 = make_game(db, steam_appid=504, name="Recent Off")

    ug1 = make_user_game(db, u_on, g1, playtime_minutes=60, status="playing")
    ug1.last_played = now - timedelta(days=90)
    ug2 = make_user_game(db, u_on, g2, playtime_minutes=60, status="playing")
    ug2.last_played = now - timedelta(days=1)
    ug3 = make_user_game(db, u_off, g3, playtime_minutes=60, status="playing")
    ug3.last_played = now - timedelta(days=90)
    ug4 = make_user_game(db, u_off, g4, playtime_minutes=60, status="playing")
    ug4.last_played = now - timedelta(days=1)
    db.commit()

    with patch("services.library_cache.library_changed") as mock_bust:
        summary = run_daily_auto_pause(db, now=now)

    db.refresh(ug1)
    db.refresh(ug3)
    assert summary == {"users_checked": 1, "paused": 1, "resumed": 0}
    assert ug1.status == "paused"
    assert ug3.status == "playing"
    mock_bust.assert_called_once_with(u_on.id)
