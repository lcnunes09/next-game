"""
Unit tests for services/completion_capture.py — deriving a real, evidence-
backed date for when a game first reached 100% achievement/trophy
completion from the platform's own per-achievement data.
"""
from datetime import datetime
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy.orm import Session

import platforms
from models import UserGameAchievement
from services import achievement_detail, completion_capture
from tests.conftest import make_game, make_user, make_user_game, make_user_game_source


def _complete_source(db: Session, ug, platform: str, **kwargs) -> "UserGameSource":
    source = make_user_game_source(db, ug, platform, platform_game_id="1", **kwargs)
    source.achievements_unlocked = 10
    source.achievements_total = 10
    db.commit()
    db.refresh(source)
    return source


def _mark_ug_complete(db: Session, ug) -> None:
    """backfill_completion_dates scopes on UserGame.achievement_score, the
    aggregate recompute() would normally set — set it directly here since
    these tests build the source's own counts by hand."""
    ug.achievement_score = 100.0
    db.commit()


class TestCaptureCompletionDateSync:
    def test_xbox_needs_no_fetch_and_reads_already_persisted_rows(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=None, igdb_id=1)
        ug = make_user_game(db, user, game)
        source = _complete_source(db, ug, platforms.XBOX)
        achievement_detail.upsert_achievements(db, source, [
            {"external_key": "1", "unlocked": True, "unlocked_at": datetime(2026, 3, 1)},
            {"external_key": "2", "unlocked": True, "unlocked_at": datetime(2026, 3, 5)},
        ])

        date = completion_capture.capture_completion_date_sync(db, ug, source)

        assert date == datetime(2026, 3, 5)
        assert ug.completed_at == datetime(2026, 3, 5)

    def test_psn_fetches_trophy_detail_and_prefers_the_platinum_date(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=None, igdb_id=1)
        ug = make_user_game(db, user, game)
        source = _complete_source(
            db, ug, platforms.PS5,
            platform_extra={"np_communication_id": "NPWR00001_00"},
        )
        from services import sync_state
        sync_state.ensure_account(db, user, platforms.PLAYSTATION, "psn-account-1")
        from models import PlatformAccount
        account = db.query(PlatformAccount).filter(
            PlatformAccount.user_id == user.id, PlatformAccount.platform == platforms.PLAYSTATION,
        ).first()
        account.oauth_token = "fake-npsso"
        db.commit()

        with patch("services.psn.fetch_trophy_detail") as mock_fetch:
            mock_fetch.return_value = [
                {"external_key": "1", "unlocked": True, "trophy_type": "gold",
                 "unlocked_at": datetime(2026, 3, 10)},
                {"external_key": "2", "unlocked": True, "trophy_type": "platinum",
                 "unlocked_at": datetime(2026, 3, 8)},
            ]
            date = completion_capture.capture_completion_date_sync(db, ug, source)

        # The platinum trophy's own date wins even though it isn't the latest.
        assert date == datetime(2026, 3, 8)
        assert ug.completed_at == datetime(2026, 3, 8)

    def test_falls_back_to_latest_unlock_when_no_platinum_row_exists(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=None, igdb_id=1)
        ug = make_user_game(db, user, game)
        source = _complete_source(
            db, ug, platforms.PS5,
            platform_extra={"np_communication_id": "NPWR00001_00"},
        )
        from services import sync_state
        sync_state.ensure_account(db, user, platforms.PLAYSTATION, "psn-account-1")
        from models import PlatformAccount
        account = db.query(PlatformAccount).filter(
            PlatformAccount.user_id == user.id, PlatformAccount.platform == platforms.PLAYSTATION,
        ).first()
        account.oauth_token = "fake-npsso"
        db.commit()

        with patch("services.psn.fetch_trophy_detail") as mock_fetch:
            mock_fetch.return_value = [
                {"external_key": "1", "unlocked": True, "trophy_type": "gold",
                 "unlocked_at": datetime(2026, 3, 10)},
                {"external_key": "2", "unlocked": True, "trophy_type": "silver",
                 "unlocked_at": datetime(2026, 3, 12)},
            ]
            date = completion_capture.capture_completion_date_sync(db, ug, source)

        assert date == datetime(2026, 3, 12)

    def test_does_nothing_when_the_source_has_not_reached_100_percent(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=None, igdb_id=1)
        ug = make_user_game(db, user, game)
        source = make_user_game_source(db, ug, platforms.XBOX, platform_game_id="1")
        source.achievements_unlocked = 3
        source.achievements_total = 10
        db.commit()

        date = completion_capture.capture_completion_date_sync(db, ug, source)

        assert date is None
        assert ug.completed_at is None

    def test_never_overwrites_an_already_captured_date(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=None, igdb_id=1)
        ug = make_user_game(db, user, game)
        ug.completed_at = datetime(2025, 1, 1)
        db.commit()
        source = _complete_source(db, ug, platforms.XBOX)
        achievement_detail.upsert_achievements(db, source, [
            {"external_key": "1", "unlocked": True, "unlocked_at": datetime(2026, 3, 5)},
        ])

        date = completion_capture.capture_completion_date_sync(db, ug, source)

        assert date is None
        assert ug.completed_at == datetime(2025, 1, 1)

    def test_steam_is_not_handled_by_the_sync_path(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=1)
        ug = make_user_game(db, user, game)
        source = _complete_source(db, ug, platforms.STEAM)

        date = completion_capture.capture_completion_date_sync(db, ug, source)

        assert date is None
        assert ug.completed_at is None

    def test_a_fetch_returning_no_dated_entries_leaves_completed_at_null(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=None, igdb_id=1)
        ug = make_user_game(db, user, game)
        source = _complete_source(
            db, ug, platforms.PS5,
            platform_extra={"np_communication_id": "NPWR00001_00"},
        )
        from services import sync_state
        sync_state.ensure_account(db, user, platforms.PLAYSTATION, "psn-account-1")
        from models import PlatformAccount
        account = db.query(PlatformAccount).filter(
            PlatformAccount.user_id == user.id, PlatformAccount.platform == platforms.PLAYSTATION,
        ).first()
        account.oauth_token = "fake-npsso"
        db.commit()

        with patch("services.psn.fetch_trophy_detail") as mock_fetch:
            mock_fetch.return_value = None
            date = completion_capture.capture_completion_date_sync(db, ug, source)

        assert date is None
        assert ug.completed_at is None


@pytest.mark.asyncio
class TestCaptureCompletionDateAsync:
    async def test_steam_fetches_achievement_detail_and_takes_the_latest_unlock(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=570)
        ug = make_user_game(db, user, game)
        source = _complete_source(db, ug, platforms.STEAM)

        with patch("api.steam.fetch_achievement_detail", new_callable=AsyncMock) as mock_fetch:
            mock_fetch.return_value = [
                {"external_key": "ACH_1", "unlocked": True, "unlocked_at": datetime(2026, 4, 1)},
                {"external_key": "ACH_2", "unlocked": True, "unlocked_at": datetime(2026, 4, 3)},
            ]
            date = await completion_capture.capture_completion_date_async(db, ug, source, steam_id="7656119800")

        assert date == datetime(2026, 4, 3)
        assert ug.completed_at == datetime(2026, 4, 3)

    async def test_does_nothing_when_not_yet_100_percent(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=570)
        ug = make_user_game(db, user, game)
        source = make_user_game_source(db, ug, platforms.STEAM, platform_game_id="1")
        source.achievements_unlocked = 4
        source.achievements_total = 10
        db.commit()

        with patch("api.steam.fetch_achievement_detail", new_callable=AsyncMock) as mock_fetch:
            date = await completion_capture.capture_completion_date_async(db, ug, source, steam_id="7656119800")

        mock_fetch.assert_not_awaited()
        assert date is None

    async def test_never_overwrites_an_already_captured_date(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=570)
        ug = make_user_game(db, user, game)
        ug.completed_at = datetime(2025, 1, 1)
        db.commit()
        source = _complete_source(db, ug, platforms.STEAM)

        with patch("api.steam.fetch_achievement_detail", new_callable=AsyncMock) as mock_fetch:
            date = await completion_capture.capture_completion_date_async(db, ug, source, steam_id="7656119800")

        mock_fetch.assert_not_awaited()
        assert date is None
        assert ug.completed_at == datetime(2025, 1, 1)

    async def test_xbox_and_psn_are_not_handled_by_the_async_path(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=None, igdb_id=1)
        ug = make_user_game(db, user, game)
        source = _complete_source(db, ug, platforms.XBOX)

        date = await completion_capture.capture_completion_date_async(db, ug, source, steam_id=None)

        assert date is None


@pytest.mark.asyncio
class TestBackfillCompletionDates:
    async def test_resolves_an_already_100_percent_xbox_game(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=None, igdb_id=1)
        ug = make_user_game(db, user, game)
        source = _complete_source(db, ug, platforms.XBOX)
        achievement_detail.upsert_achievements(db, source, [
            {"external_key": "1", "unlocked": True, "unlocked_at": datetime(2026, 3, 5)},
        ])
        _mark_ug_complete(db, ug)

        resolved = await completion_capture.backfill_completion_dates(db)

        assert resolved == 1
        db.refresh(ug)
        assert ug.completed_at == datetime(2026, 3, 5)

    async def test_ignores_games_not_at_100_percent(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=None, igdb_id=1)
        ug = make_user_game(db, user, game)
        source = make_user_game_source(db, ug, platforms.XBOX, platform_game_id="1")
        source.achievements_unlocked = 3
        source.achievements_total = 10
        db.commit()

        resolved = await completion_capture.backfill_completion_dates(db)

        assert resolved == 0
        assert ug.completed_at is None

    async def test_ignores_games_that_already_have_a_completed_at(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=None, igdb_id=1)
        ug = make_user_game(db, user, game)
        ug.completed_at = datetime(2025, 1, 1)
        db.commit()
        source = _complete_source(db, ug, platforms.XBOX)
        achievement_detail.upsert_achievements(db, source, [
            {"external_key": "1", "unlocked": True, "unlocked_at": datetime(2026, 3, 5)},
        ])
        _mark_ug_complete(db, ug)

        resolved = await completion_capture.backfill_completion_dates(db)

        assert resolved == 0
        assert ug.completed_at == datetime(2025, 1, 1)

    async def test_respects_an_optional_id_scope(self, db: Session):
        user = make_user(db)
        game1 = make_game(db, steam_appid=None, igdb_id=1)
        game2 = make_game(db, steam_appid=None, igdb_id=2)
        ug1 = make_user_game(db, user, game1)
        ug2 = make_user_game(db, user, game2)
        for ug in (ug1, ug2):
            source = _complete_source(db, ug, platforms.XBOX)
            achievement_detail.upsert_achievements(db, source, [
                {"external_key": "1", "unlocked": True, "unlocked_at": datetime(2026, 3, 5)},
            ])
            _mark_ug_complete(db, ug)

        resolved = await completion_capture.backfill_completion_dates(db, user_game_ids=[ug1.id])

        assert resolved == 1
        db.refresh(ug1)
        db.refresh(ug2)
        assert ug1.completed_at is not None
        assert ug2.completed_at is None

    async def test_a_fetch_that_resolves_nothing_for_one_game_does_not_block_the_rest(self, db: Session):
        user = make_user(db)
        from services import sync_state
        sync_state.ensure_account(db, user, platforms.PLAYSTATION, "psn-account-1")
        from models import PlatformAccount
        account = db.query(PlatformAccount).filter(
            PlatformAccount.user_id == user.id, PlatformAccount.platform == platforms.PLAYSTATION,
        ).first()
        account.oauth_token = "fake-npsso"
        db.commit()

        game1 = make_game(db, steam_appid=None, igdb_id=1)
        game2 = make_game(db, steam_appid=None, igdb_id=2)
        ug1 = make_user_game(db, user, game1)
        ug2 = make_user_game(db, user, game2)
        _complete_source(db, ug1, platforms.PS5, platform_extra={"np_communication_id": "NPWR00001_00"})
        _complete_source(db, ug2, platforms.PS5, platform_extra={"np_communication_id": "NPWR00002_00"})
        _mark_ug_complete(db, ug1)
        _mark_ug_complete(db, ug2)

        with patch("services.psn.fetch_trophy_detail") as mock_fetch:
            mock_fetch.side_effect = [
                None,  # simulates a rate-limited/failed fetch for the first game
                [{"external_key": "1", "unlocked": True, "trophy_type": "platinum",
                  "unlocked_at": datetime(2026, 3, 5)}],
            ]
            resolved = await completion_capture.backfill_completion_dates(db)

        assert resolved == 1
        db.refresh(ug1)
        db.refresh(ug2)
        assert ug1.completed_at is None
        assert ug2.completed_at == datetime(2026, 3, 5)
