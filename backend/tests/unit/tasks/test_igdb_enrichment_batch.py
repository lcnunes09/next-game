"""
The hourly IGDB enrichment batch.

This ran every hour for days and enriched nothing. One game — "Into the Breach",
which existed as both a Steam library row and a catalog row — raised a
UniqueViolation during its merge, and the poisoned session made every remaining
game in the batch fail too. 181 library games stayed unenriched as a result,
which is 77% of a library the recommender then had no genres for.
"""
import pytest

import api.igdb
from models import Game
from tasks.sync_tasks import enrich_pending_games
from tests.conftest import make_game, make_user, make_user_game


@pytest.fixture
def enricher(monkeypatch):
    """Stand in for the real IGDB call; records what it was asked to enrich."""
    seen = []

    def install(behaviour):
        async def fake(game, db):
            seen.append(game.name)
            return behaviour(game, db)

        monkeypatch.setattr(api.igdb, "enrich_game", fake)
        return seen

    return install


def _mark_enriched(game, db):
    from datetime import datetime, timezone

    game.igdb_enriched_at = datetime.now(timezone.utc)
    db.commit()
    return True


#: An appid some other row already holds. Taking it is what production actually
#: did, and it is the failure that poisons the session — a plain raised
#: exception does not, so these tests would pass with or without the fix.
BLOCKED_APPID = 590380


def _collide_on_appid(game, db_):
    """Reproduce the production failure: a flush the unique index rejects."""
    game.steam_appid = BLOCKED_APPID
    db_.commit()


class TestOneBadGameDoesNotCostTheBatch:
    def test_the_rest_of_the_batch_still_runs(self, db, enricher):
        def behaviour(game, db_):
            if game.name == "Into the Breach":
                _collide_on_appid(game, db_)
            return _mark_enriched(game, db_)

        make_game(db, steam_appid=BLOCKED_APPID, name="Blocker")  # already enriched
        make_game(db, steam_appid=1, name="Into the Breach", igdb_enriched_at=None)
        make_game(db, steam_appid=2, name="Balatro", igdb_enriched_at=None)
        make_game(db, steam_appid=3, name="Hades", igdb_enriched_at=None)
        enricher(behaviour)

        result = enrich_pending_games(db)

        assert result["processed"] == 3
        assert result["enriched"] == 2
        assert result["failed"] == 1

    def test_the_failure_is_counted_not_swallowed(self, db, enricher):
        make_game(db, steam_appid=BLOCKED_APPID, name="Blocker")
        make_game(db, steam_appid=1, name="Broken", igdb_enriched_at=None)
        enricher(_collide_on_appid)

        assert enrich_pending_games(db)["failed"] == 1

    def test_the_session_is_usable_afterwards(self, db, enricher):
        """The rollback is the whole point — without it the session is dead."""
        make_game(db, steam_appid=BLOCKED_APPID, name="Blocker")
        make_game(db, steam_appid=1, name="Broken", igdb_enriched_at=None)
        enricher(_collide_on_appid)

        enrich_pending_games(db)

        assert db.query(Game).count() == 2  # would raise PendingRollbackError


class TestLibraryGamesGoFirst:
    def test_owned_games_are_enriched_before_catalog_ones(self, db, enricher):
        """
        The catalog arrives from IGDB already enriched, so anything unenriched
        is a game someone owns. An arbitrary batch could leave them last.
        """
        user = make_user(db)
        for i in range(5):
            make_game(db, steam_appid=100 + i, name=f"Catalog {i}", igdb_enriched_at=None)
        owned_game = make_game(db, steam_appid=999, name="Owned", igdb_enriched_at=None)
        make_user_game(db, user, owned_game)

        seen = enricher(_mark_enriched)
        enrich_pending_games(db, batch_size=1)

        assert seen == ["Owned"]

    def test_a_batch_covers_catalog_games_once_the_library_is_done(self, db, enricher):
        user = make_user(db)
        owned_game = make_game(db, steam_appid=999, name="Owned", igdb_enriched_at=None)
        make_user_game(db, user, owned_game)
        make_game(db, steam_appid=100, name="Catalog", igdb_enriched_at=None)

        seen = enricher(_mark_enriched)
        enrich_pending_games(db, batch_size=10)

        assert seen == ["Owned", "Catalog"]


class TestBatchSelection:
    def test_already_enriched_games_are_left_alone(self, db, enricher):
        make_game(db, steam_appid=1, name="Done")  # enriched by default
        seen = enricher(_mark_enriched)

        result = enrich_pending_games(db)

        assert result["processed"] == 0
        assert seen == []

    def test_the_batch_size_is_respected(self, db, enricher):
        for i in range(10):
            make_game(db, steam_appid=200 + i, name=f"Game {i}", igdb_enriched_at=None)
        enricher(_mark_enriched)

        assert enrich_pending_games(db, batch_size=4)["processed"] == 4

    def test_an_empty_queue_is_not_an_error(self, db, enricher):
        enricher(_mark_enriched)
        assert enrich_pending_games(db) == {"processed": 0, "enriched": 0, "failed": 0}

    def test_the_default_batch_covers_a_backlog_well_over_the_old_50_game_size(self, db, enricher):
        """Regression guard for the raised IGDB_ENRICH_BATCH default — a
        real unenriched backlog (a fresh install, or a big batch of newly-
        ingested catalog rows) used to take days to clear at 50/hour."""
        from tasks.sync_tasks import IGDB_ENRICH_BATCH

        assert IGDB_ENRICH_BATCH > 50
        for i in range(60):
            make_game(db, steam_appid=300 + i, name=f"Backlog {i}", igdb_enriched_at=None)
        enricher(_mark_enriched)

        assert enrich_pending_games(db)["processed"] == 60

    def test_a_refused_match_counts_as_processed_not_enriched(self, db, enricher):
        """best_match returning nothing is a normal outcome, not a failure."""
        def refuse(game, db_):
            from datetime import datetime, timezone
            game.igdb_enriched_at = datetime.now(timezone.utc)
            db_.commit()
            return False

        make_game(db, steam_appid=1, name="Obscure Thing", igdb_enriched_at=None)
        enricher(refuse)

        result = enrich_pending_games(db)
        assert result == {"processed": 1, "enriched": 0, "failed": 0}


class TestStopsCleanlyWhenTheRateLimitBudgetRunsOut:
    """
    A RateLimitTimeout means every remaining game in the batch would fail
    identically — the budget is exhausted, not this one game. The loop must
    stop rather than count it as a per-game failure, and report only the
    games it actually got to before stopping.
    """

    def test_breaks_the_loop_and_reports_partial_progress(self, db, enricher, monkeypatch):
        import api.igdb
        from services.rate_limiter import RateLimitTimeout

        for i in range(5):
            make_game(db, steam_appid=300 + i, name=f"Game {i}", igdb_enriched_at=None)

        calls = []

        async def fake(game, db_):
            calls.append(game.name)
            if len(calls) == 3:
                raise RateLimitTimeout("no budget")
            return _mark_enriched(game, db_)

        monkeypatch.setattr(api.igdb, "enrich_game", fake)

        result = enrich_pending_games(db)

        assert len(calls) == 3  # stopped at the game that hit the timeout
        assert result == {"processed": 2, "enriched": 2, "failed": 0}
