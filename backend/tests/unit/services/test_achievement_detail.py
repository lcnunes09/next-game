"""
Unit tests for services/achievement_detail.py — persisting per-achievement/
trophy detail behind UserGameSource's aggregate counts, and the lazy,
on-demand dispatch that fetches it (Steam/PSN only; Xbox is persisted
during its own normal sync, see test_xbox_sync.py).
"""
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy.orm import Session

import platforms
from models import PlatformAccount, UserGameAchievement
from services import achievement_detail, sync_state
from services.rate_limiter import Lane
from tests.conftest import make_game, make_user, make_user_game, make_user_game_source


class TestUpsertAchievements:
    def test_inserts_new_rows(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=1)
        ug = make_user_game(db, user, game)
        source = make_user_game_source(db, ug, platforms.STEAM, platform_game_id="1")

        rows = achievement_detail.upsert_achievements(db, source, [
            {"external_key": "ACH_1", "name": "First Steps", "description": "Take your first step.",
             "unlocked": True, "unlocked_at": datetime(2026, 1, 1, tzinfo=timezone.utc)},
            {"external_key": "ACH_2", "name": "Finish The Story", "unlocked": False},
        ])

        assert len(rows) == 2
        assert db.query(UserGameAchievement).count() == 2

    def test_updates_an_existing_row_by_external_key_rather_than_duplicating(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=1)
        ug = make_user_game(db, user, game)
        source = make_user_game_source(db, ug, platforms.STEAM, platform_game_id="1")

        achievement_detail.upsert_achievements(db, source, [
            {"external_key": "ACH_1", "name": "First Steps", "unlocked": False},
        ])
        achievement_detail.upsert_achievements(db, source, [
            {"external_key": "ACH_1", "name": "First Steps", "unlocked": True,
             "unlocked_at": datetime(2026, 1, 1, tzinfo=timezone.utc)},
        ])

        assert db.query(UserGameAchievement).count() == 1
        row = db.query(UserGameAchievement).one()
        assert row.unlocked is True

    def test_skips_entries_with_no_external_key(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=1)
        ug = make_user_game(db, user, game)
        source = make_user_game_source(db, ug, platforms.STEAM, platform_game_id="1")

        rows = achievement_detail.upsert_achievements(db, source, [{"name": "No Key", "unlocked": True}])

        assert rows == []
        assert db.query(UserGameAchievement).count() == 0

    def test_two_sources_of_the_same_game_do_not_collide(self, db: Session):
        """A Steam and an Xbox copy of the same game have independently
        unlocked achievement lists — the same external_key on two different
        sources must not overwrite each other."""
        user = make_user(db)
        game = make_game(db, steam_appid=1)
        ug = make_user_game(db, user, game)
        steam_source = make_user_game_source(db, ug, platforms.STEAM, platform_game_id="1")
        xbox_source = make_user_game_source(db, ug, platforms.XBOX, platform_game_id="1")

        achievement_detail.upsert_achievements(db, steam_source, [{"external_key": "1", "unlocked": True}])
        achievement_detail.upsert_achievements(db, xbox_source, [{"external_key": "1", "unlocked": False}])

        assert db.query(UserGameAchievement).count() == 2

    def test_persists_all_hub_metadata_columns_idempotently(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=1)
        ug = make_user_game(db, user, game)
        source = make_user_game_source(db, ug, platforms.PS5, platform_game_id="PPSA1")

        achievement_detail.upsert_achievements(db, source, [{
            "external_key": "1",
            "name": "Platinum",
            "unlocked": True,
            "trophy_group_id": "default",
            "trophy_type": "platinum",
            "rarity_pct": 3.4,
            "points": 300,
            "is_rare": True,
            "is_base_game": True,
            "set_id": "default",
            "set_name": "Base Game",
            "icon_url": "https://img.example/plat.png",
        }])
        row = db.query(UserGameAchievement).one()
        assert row.rarity_pct == 3.4
        assert row.points == 300
        assert row.is_rare is True
        assert row.is_base_game is True
        assert row.set_id == "default"
        assert row.set_name == "Base Game"
        assert row.icon_url == "https://img.example/plat.png"


class TestNeedsFetch:
    def test_true_when_nothing_persisted_yet(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=1)
        ug = make_user_game(db, user, game)
        source = make_user_game_source(db, ug, platforms.STEAM, platform_game_id="1")

        assert achievement_detail.needs_fetch(source) is True

    def test_false_when_recently_fetched(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=1)
        ug = make_user_game(db, user, game)
        source = make_user_game_source(db, ug, platforms.STEAM, platform_game_id="1")
        achievement_detail.upsert_achievements(db, source, [{"external_key": "1", "unlocked": True}])

        assert achievement_detail.needs_fetch(source) is False

    def test_true_when_last_fetch_is_older_than_the_staleness_window(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=1)
        ug = make_user_game(db, user, game)
        source = make_user_game_source(db, ug, platforms.STEAM, platform_game_id="1")
        achievement_detail.upsert_achievements(db, source, [{"external_key": "1", "unlocked": True}])
        row = db.query(UserGameAchievement).one()
        row.fetched_at = datetime.now(timezone.utc) - timedelta(days=achievement_detail.DETAIL_STALENESS_DAYS + 1)
        db.commit()
        db.refresh(source)

        assert achievement_detail.needs_fetch(source) is True


@pytest.mark.asyncio
class TestFetchAndPersistAchievementDetail:
    async def test_steam_source_fetches_and_persists(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=1)
        ug = make_user_game(db, user, game)
        source = make_user_game_source(db, ug, platforms.STEAM, platform_game_id="570")

        with patch("api.steam.fetch_achievement_detail", new_callable=AsyncMock) as mock_fetch:
            mock_fetch.return_value = [{"external_key": "ACH_1", "name": "First Steps", "unlocked": True}]
            rows = await achievement_detail.fetch_and_persist_achievement_detail(db, source, steam_id="7656119800")

        # A person opening a game uses the interactive lane of the shared budget.
        mock_fetch.assert_awaited_once_with("7656119800", 570, lane=Lane.INTERACTIVE)
        assert len(rows) == 1
        assert db.query(UserGameAchievement).count() == 1

    async def test_background_callers_can_ask_for_the_background_lane(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=1)
        ug = make_user_game(db, user, game)
        source = make_user_game_source(db, ug, platforms.STEAM, platform_game_id="570")

        with patch("api.steam.fetch_achievement_detail", new_callable=AsyncMock) as mock_fetch:
            mock_fetch.return_value = [{"external_key": "ACH_1", "unlocked": True}]
            await achievement_detail.fetch_and_persist_achievement_detail(
                db, source, steam_id="7656119800", lane=Lane.BACKGROUND,
            )

        mock_fetch.assert_awaited_once_with("7656119800", 570, lane=Lane.BACKGROUND)

    async def test_steam_source_with_no_steam_id_fetches_nothing(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=1)
        ug = make_user_game(db, user, game)
        source = make_user_game_source(db, ug, platforms.STEAM, platform_game_id="570")

        with patch("api.steam.fetch_achievement_detail", new_callable=AsyncMock) as mock_fetch:
            rows = await achievement_detail.fetch_and_persist_achievement_detail(db, source, steam_id=None)

        mock_fetch.assert_not_awaited()
        assert rows == []

    async def test_xbox_source_is_a_no_op_here(self, db: Session):
        """Xbox detail is persisted during the normal sync path
        (test_xbox_sync.py) — this dispatcher has nothing to do for it."""
        user = make_user(db)
        game = make_game(db, steam_appid=1)
        ug = make_user_game(db, user, game)
        source = make_user_game_source(db, ug, platforms.XBOX, platform_game_id="1")

        rows = await achievement_detail.fetch_and_persist_achievement_detail(db, source, steam_id="7656119800")

        assert rows == []

    async def test_generic_playstation_source_with_no_console_is_a_no_op(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=1)
        ug = make_user_game(db, user, game)
        source = make_user_game_source(db, ug, platforms.PLAYSTATION, platform_game_id="1")

        rows = await achievement_detail.fetch_and_persist_achievement_detail(db, source)

        assert rows == []

    async def test_psn_source_fetches_and_persists(self, db: Session):
        user = make_user(db)
        sync_state.ensure_account(db, user, platforms.PLAYSTATION, "psn-account-1")
        account = db.query(PlatformAccount).filter(
            PlatformAccount.user_id == user.id, PlatformAccount.platform == platforms.PLAYSTATION,
        ).first()
        account.oauth_token = "fake-npsso"
        db.commit()

        game = make_game(db, steam_appid=None, igdb_id=1)
        ug = make_user_game(db, user, game)
        source = make_user_game_source(
            db, ug, platforms.PS5, platform_game_id="PPSA00001_00",
            platform_extra={"np_communication_id": "NPWR00001_00"},
        )

        with patch("services.psn.fetch_trophy_detail") as mock_fetch:
            mock_fetch.return_value = [{"external_key": "1", "name": "First Steps", "unlocked": True}]
            rows = await achievement_detail.fetch_and_persist_achievement_detail(db, source)

        mock_fetch.assert_called_once_with("fake-npsso", "NPWR00001_00", platforms.PS5)
        assert len(rows) == 1

    async def test_psn_source_with_no_np_communication_id_fetches_nothing(self, db: Session):
        user = make_user(db)
        sync_state.ensure_account(db, user, platforms.PLAYSTATION, "psn-account-1")
        game = make_game(db, steam_appid=None, igdb_id=1)
        ug = make_user_game(db, user, game)
        source = make_user_game_source(db, ug, platforms.PS5, platform_game_id="PPSA00001_00")

        with patch("services.psn.fetch_trophy_detail") as mock_fetch:
            rows = await achievement_detail.fetch_and_persist_achievement_detail(db, source)

        mock_fetch.assert_not_called()
        assert rows == []

    async def test_psn_source_with_no_linked_account_fetches_nothing(self, db: Session):
        user = make_user(db)  # Steam-only account, no PlayStation PlatformAccount
        game = make_game(db, steam_appid=None, igdb_id=1)
        ug = make_user_game(db, user, game)
        source = make_user_game_source(
            db, ug, platforms.PS5, platform_game_id="PPSA00001_00",
            platform_extra={"np_communication_id": "NPWR00001_00"},
        )

        with patch("services.psn.fetch_trophy_detail") as mock_fetch:
            rows = await achievement_detail.fetch_and_persist_achievement_detail(db, source)

        mock_fetch.assert_not_called()
        assert rows == []

    async def test_a_fetch_exception_is_swallowed_not_raised(self, db: Session):
        user = make_user(db)
        game = make_game(db, steam_appid=1)
        ug = make_user_game(db, user, game)
        source = make_user_game_source(db, ug, platforms.STEAM, platform_game_id="570")

        with patch("api.steam.fetch_achievement_detail", new_callable=AsyncMock) as mock_fetch:
            mock_fetch.side_effect = RuntimeError("network exploded")
            rows = await achievement_detail.fetch_and_persist_achievement_detail(db, source, steam_id="7656119800")

        assert rows == []


@pytest.mark.asyncio
class TestFetchDetailOutcome:
    """The background fetch must tell "the platform answered with nothing" from
    "the call did not work", so trouble never counts against a game."""

    def _steam(self, db):
        user = make_user(db)
        ug = make_user_game(db, user, make_game(db, steam_appid=1))
        return make_user_game_source(db, ug, platforms.STEAM, platform_game_id="570")

    async def test_a_steam_answer_with_achievements_is_answered_and_saved(self, db: Session):
        source = self._steam(db)
        with patch("api.steam.fetch_achievement_detail", new_callable=AsyncMock) as fetch:
            fetch.return_value = [{"external_key": "A", "unlocked": True}]
            outcome, rows = await achievement_detail.fetch_detail_outcome(db, source, steam_id="1", lane=Lane.BACKGROUND)
        assert outcome == "answered" and len(rows) == 1

    async def test_a_steam_answer_with_no_achievements_is_answered_and_empty(self, db: Session):
        source = self._steam(db)
        with patch("api.steam.fetch_achievement_detail", new_callable=AsyncMock) as fetch:
            fetch.return_value = []
            assert await achievement_detail.fetch_detail_outcome(db, source, steam_id="1") == ("answered", [])

    async def test_a_steam_call_that_failed_is_unavailable(self, db: Session):
        source = self._steam(db)
        with patch("api.steam.fetch_achievement_detail", new_callable=AsyncMock) as fetch:
            fetch.return_value = None
            assert await achievement_detail.fetch_detail_outcome(db, source, steam_id="1") == ("unavailable", [])

    async def test_an_exception_is_unavailable_and_never_raised(self, db: Session):
        source = self._steam(db)
        with patch("api.steam.fetch_achievement_detail", new_callable=AsyncMock) as fetch:
            fetch.side_effect = RuntimeError("network down")
            assert await achievement_detail.fetch_detail_outcome(db, source, steam_id="1") == ("unavailable", [])

    async def test_no_steam_id_is_unavailable(self, db: Session):
        source = self._steam(db)
        assert await achievement_detail.fetch_detail_outcome(db, source, steam_id=None) == ("unavailable", [])

    async def test_a_playstation_failure_is_unavailable_and_a_list_is_answered(self, db: Session):
        user = make_user(db)
        ug = make_user_game(db, user, make_game(db, steam_appid=2))
        source = make_user_game_source(db, ug, platforms.PS5, platform_extra={"np_communication_id": "NPWR1"})
        db.add(PlatformAccount(user_id=user.id, platform=platforms.PLAYSTATION, platform_user_id="p", oauth_token="tok"))
        db.commit()
        with patch("services.psn.fetch_trophy_detail") as fetch:
            fetch.return_value = None
            assert await achievement_detail.fetch_detail_outcome(db, source) == ("unavailable", [])
            fetch.return_value = []
            assert await achievement_detail.fetch_detail_outcome(db, source) == ("answered", [])

    async def test_a_playstation_copy_with_no_title_id_is_a_real_empty_answer(self, db: Session):
        user = make_user(db)
        ug = make_user_game(db, user, make_game(db, steam_appid=3))
        source = make_user_game_source(db, ug, platforms.PS5)
        assert await achievement_detail.fetch_detail_outcome(db, source) == ("answered", [])
