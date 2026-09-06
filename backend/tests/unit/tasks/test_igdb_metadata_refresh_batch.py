"""
The weekly stale-IGDB-metadata refresh — the sibling of enrich_pending_games
(test_igdb_enrichment_batch.py) for games that already have a confident
match. enrich_pending_games never asks IGDB about a game twice, so a genre
IGDB adds after the initial match never reaches an already-enriched row.
"""
from datetime import datetime, timedelta, timezone

import pytest

import api.igdb
from models import Game
from tasks.sync_tasks import IGDB_METADATA_STALENESS_DAYS, refresh_stale_igdb_metadata
from tests.conftest import make_game, make_user, make_user_game


def _stale(days: int = IGDB_METADATA_STALENESS_DAYS + 1):
    return datetime.now(timezone.utc) - timedelta(days=days)


def _fresh():
    return datetime.now(timezone.utc) - timedelta(days=IGDB_METADATA_STALENESS_DAYS - 1)


@pytest.fixture
def refresher(monkeypatch):
    """Stand in for the real IGDB call; records what it was asked to refresh."""
    seen = []

    def install(behaviour):
        async def fake(game, db):
            seen.append(game.name)
            return behaviour(game, db)

        monkeypatch.setattr(api.igdb, "enrich_game", fake)
        return seen

    return install


def _mark_refreshed(game, db):
    game.igdb_enriched_at = datetime.now(timezone.utc)
    db.commit()
    return True


class TestStalenessSelection:
    def test_a_stale_confidently_matched_game_is_selected(self, db, refresher):
        make_game(db, steam_appid=1, name="Stale", igdb_enriched_at=_stale(), igdb_match_method="steam_appid")
        seen = refresher(_mark_refreshed)

        result = refresh_stale_igdb_metadata(db)

        assert seen == ["Stale"]
        assert result == {"processed": 1, "refreshed": 1, "failed": 0}

    def test_a_recently_matched_game_is_left_alone(self, db, refresher):
        make_game(db, steam_appid=1, name="Fresh", igdb_enriched_at=_fresh(), igdb_match_method="steam_appid")
        seen = refresher(_mark_refreshed)

        result = refresh_stale_igdb_metadata(db)

        assert seen == []
        assert result == {"processed": 0, "refreshed": 0, "failed": 0}

    def test_a_never_enriched_game_is_left_to_enrich_pending_games(self, db, refresher):
        """igdb_enriched_at IS NULL is the other task's job entirely."""
        make_game(db, steam_appid=1, name="Unenriched", igdb_enriched_at=None)
        seen = refresher(_mark_refreshed)

        refresh_stale_igdb_metadata(db)

        assert seen == []

    def test_a_stale_unmatched_game_is_left_to_recheck_unmatched_task(self, db, refresher):
        """method="none" is recheck_unmatched_task's job, not this one's —
        a "found nothing" game is a different problem than a "found
        something, might be outdated" one."""
        make_game(db, steam_appid=1, name="Never Matched", igdb_enriched_at=_stale(), igdb_match_method="none")
        seen = refresher(_mark_refreshed)

        refresh_stale_igdb_metadata(db)

        assert seen == []


class TestOwnedGamesGoFirst:
    def test_owned_games_are_refreshed_before_catalog_ones(self, db, refresher):
        user = make_user(db)
        for i in range(5):
            make_game(db, steam_appid=100 + i, name=f"Catalog {i}", igdb_enriched_at=_stale(), igdb_match_method="name_exact")
        owned_game = make_game(db, steam_appid=999, name="Owned", igdb_enriched_at=_stale(), igdb_match_method="steam_appid")
        make_user_game(db, user, owned_game)

        seen = refresher(_mark_refreshed)
        refresh_stale_igdb_metadata(db, batch_size=1)

        assert seen == ["Owned"]

    def test_the_oldest_check_within_a_tier_goes_first(self, db, refresher):
        user = make_user(db)
        newer_owned = make_game(db, steam_appid=1, name="Newer Owned", igdb_enriched_at=_stale(days=100), igdb_match_method="steam_appid")
        older_owned = make_game(db, steam_appid=2, name="Older Owned", igdb_enriched_at=_stale(days=200), igdb_match_method="steam_appid")
        make_user_game(db, user, newer_owned)
        make_user_game(db, user, older_owned)

        seen = refresher(_mark_refreshed)
        refresh_stale_igdb_metadata(db, batch_size=1)

        assert seen == ["Older Owned"]


class TestStopsCleanlyWhenTheRateLimitBudgetRunsOut:
    def test_breaks_the_loop_and_reports_partial_progress(self, db, refresher, monkeypatch):
        from services.rate_limiter import RateLimitTimeout

        for i in range(5):
            make_game(db, steam_appid=300 + i, name=f"Game {i}", igdb_enriched_at=_stale(), igdb_match_method="steam_appid")

        calls = []

        async def fake(game, db_):
            calls.append(game.name)
            if len(calls) == 3:
                raise RateLimitTimeout("no budget")
            return _mark_refreshed(game, db_)

        monkeypatch.setattr(api.igdb, "enrich_game", fake)

        result = refresh_stale_igdb_metadata(db)

        assert len(calls) == 3
        assert result == {"processed": 2, "refreshed": 2, "failed": 0}

    def test_the_session_is_usable_after_a_failure(self, db, refresher):
        """Same session-poisoning risk enrich_pending_games guards against
        — one bad flush must not cost the rest of the batch."""
        make_game(db, steam_appid=1, name="Broken", igdb_enriched_at=_stale(), igdb_match_method="steam_appid")

        def blow_up(game, db_):
            raise ValueError("boom")

        refresher(blow_up)

        result = refresh_stale_igdb_metadata(db)

        assert result == {"processed": 1, "refreshed": 0, "failed": 1}
        assert db.query(Game).count() == 1  # would raise PendingRollbackError
