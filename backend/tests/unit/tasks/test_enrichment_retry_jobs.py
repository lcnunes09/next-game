"""
The hourly IGDB and HowLongToBeat batches against games whose lookup keeps
raising: they must back off, give up, skip games that are waiting, and never
let a few permanently failing games hold back the rest. specs/enrichment-retry.md
"""
from datetime import datetime, timedelta, timezone

import pytest

import api.hltb
import api.igdb
from services import enrichment_state as es
from services.rate_limiter import RateLimitTimeout
from tasks.sync_tasks import enrich_pending_games, enrich_pending_hltb_games
from tests.conftest import make_game


def _pending(db, name, **kw):
    kw.setdefault("steam_appid", None)
    kw.setdefault("igdb_enriched_at", None)
    return make_game(db, name=name, **kw)


def _naive_now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


@pytest.fixture
def igdb(monkeypatch):
    calls = []

    def install(behaviour):
        async def fake(game, db):
            calls.append(game.name)
            return behaviour(game, db)

        monkeypatch.setattr(api.igdb, "enrich_game", fake)
        return calls

    return install


@pytest.fixture
def hltb(monkeypatch):
    calls = []

    def install(behaviour):
        async def fake(game, db):
            calls.append(game.name)
            return behaviour(game, db)

        monkeypatch.setattr(api.hltb, "enrich_game_hltb", fake)
        return calls

    return install


def _boom(game, db):
    raise RuntimeError("scraper broke")


class TestIgdbBatch:
    def test_a_failure_is_recorded_with_a_wait(self, db, igdb):
        game = _pending(db, "Bad")
        igdb(_boom)
        enrich_pending_games(db)
        db.refresh(game)
        assert game.igdb_attempts == 1
        assert game.igdb_last_error == "RuntimeError"
        assert game.igdb_next_attempt_at > _naive_now()

    def test_a_game_waiting_for_its_next_attempt_is_skipped(self, db, igdb):
        waiting = _pending(db, "Waiting", igdb_next_attempt_at=_naive_now() + timedelta(hours=1))
        calls = igdb(lambda g, d: True)
        enrich_pending_games(db)
        assert "Waiting" not in calls
        db.refresh(waiting)
        assert waiting.igdb_enriched_at is None

    def test_the_fifth_failure_stops_the_retries(self, db, igdb):
        game = _pending(db, "Hopeless", igdb_attempts=es.MAX_ATTEMPTS - 1)
        calls = igdb(_boom)
        enrich_pending_games(db)
        db.refresh(game)
        assert game.igdb_enriched_at is not None
        assert calls == ["Hopeless"]
        enrich_pending_games(db)
        assert calls == ["Hopeless"]  # not asked a second time

    def test_games_never_tried_go_before_games_that_failed_before(self, db, igdb):
        _pending(db, "A failed before", igdb_attempts=2, igdb_next_attempt_at=_naive_now() - timedelta(minutes=1))
        _pending(db, "Z fresh")
        calls = igdb(lambda g, d: True)
        enrich_pending_games(db)
        assert calls == ["Z fresh", "A failed before"]

    def test_a_rate_limit_wait_is_not_a_failure(self, db, igdb):
        game = _pending(db, "Queued")

        def limited(g, d):
            raise RateLimitTimeout("busy")

        igdb(limited)
        enrich_pending_games(db)
        db.refresh(game)
        assert game.igdb_attempts == 0

    def test_an_answer_of_any_kind_clears_earlier_failures(self, db, monkeypatch):
        # The real lookup this time: "nothing found" is an answer, so the
        # failures that came before it are forgotten.
        game = _pending(db, "Recovers", igdb_attempts=2, igdb_last_error="RuntimeError")

        async def nothing(*a, **k):
            return []

        monkeypatch.setattr(api.igdb, "search_igdb_candidates", nothing)
        enrich_pending_games(db)
        db.refresh(game)
        assert game.igdb_enriched_at is not None
        assert (game.igdb_attempts, game.igdb_last_error) == (0, None)


class TestHltbBatch:
    def test_a_failure_is_recorded_and_the_rest_of_the_batch_still_runs(self, db, hltb):
        bad = _pending(db, "Bad")
        good = _pending(db, "Good")

        def behaviour(g, d):
            if g.name == "Bad":
                raise RuntimeError("scraper broke")
            g.hltb_enriched_at = datetime.now(timezone.utc)
            d.commit()
            return True

        hltb(behaviour)
        result = enrich_pending_hltb_games(db, batch_size=10)
        db.refresh(bad)
        db.refresh(good)
        assert bad.hltb_attempts == 1 and bad.hltb_next_attempt_at > _naive_now()
        assert good.hltb_enriched_at is not None
        assert result["failed"] == 1

    def test_games_waiting_for_their_next_attempt_are_not_asked(self, db, hltb):
        _pending(db, "Waiting", hltb_next_attempt_at=_naive_now() + timedelta(hours=2))
        calls = hltb(lambda g, d: True)
        enrich_pending_hltb_games(db, batch_size=10)
        assert calls == []

    def test_failing_games_do_not_hold_back_the_ones_behind_them(self, db, hltb):
        # Ten games fail every time and fill a batch of ten; the next run must
        # reach the eleventh instead of asking the same ten again.
        for i in range(10):
            _pending(db, f"Bad {i:02d}")
        late = _pending(db, "Zed")

        def behaviour(g, d):
            if g.name.startswith("Bad"):
                raise RuntimeError("x")
            g.hltb_enriched_at = datetime.now(timezone.utc)
            d.commit()
            return True

        hltb(behaviour)
        enrich_pending_hltb_games(db, batch_size=10)
        enrich_pending_hltb_games(db, batch_size=10)
        db.refresh(late)
        assert late.hltb_enriched_at is not None

    def test_an_answer_of_any_kind_clears_earlier_failures(self, db, monkeypatch):
        game = _pending(db, "Recovers", hltb_attempts=2, hltb_last_error="RuntimeError")

        async def nothing(*a, **k):
            return None

        monkeypatch.setattr(api.hltb, "fetch_hltb_times", nothing)
        enrich_pending_hltb_games(db, batch_size=10)
        db.refresh(game)
        assert game.hltb_enriched_at is not None
        assert (game.hltb_attempts, game.hltb_last_error) == (0, None)

    def test_the_cancel_flag_stops_the_loop(self, db, hltb):
        _pending(db, "One")
        _pending(db, "Two")
        calls = hltb(lambda g, d: True)
        enrich_pending_hltb_games(db, batch_size=10, cancelled=lambda: True)
        assert calls == []
