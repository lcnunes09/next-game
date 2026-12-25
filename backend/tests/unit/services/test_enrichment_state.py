"""
Retry cap, back-off and stored state for the IGDB and HowLongToBeat lookups.

A lookup that raises used to leave no trace, so the same games were retried
every hour for ever and their detail view stayed on placeholders. These tests
pin the rules in specs/enrichment-retry.md.
"""
from datetime import datetime, timedelta

import pytest

from services import enrichment_state as es
from tests.conftest import make_game, make_user, make_user_game

NOW = datetime(2026, 12, 25, 12, 0, 0)


def _game(db, **kw):
    """An unenriched game by default (make_game's own default is enriched)."""
    kw.setdefault("igdb_enriched_at", None)
    kw.setdefault("steam_appid", None)
    return make_game(db, name=kw.pop("name", "Some Game"), **kw)


class TestRecordFailure:
    def test_first_failure_counts_and_waits_fifteen_minutes(self, db):
        game = _game(db)
        outcome = es.record_failure(db, game, "igdb", ValueError("boom"), now=NOW)
        assert outcome == "retry"
        assert game.igdb_attempts == 1
        assert game.igdb_next_attempt_at == NOW + timedelta(minutes=15)
        assert game.igdb_enriched_at is None  # still pending

    def test_the_wait_grows_with_every_failure(self, db):
        game = _game(db)
        waits = []
        for _ in range(4):
            es.record_failure(db, game, "hltb", RuntimeError("x"), now=NOW)
            waits.append(game.hltb_next_attempt_at - NOW)
        assert waits == [timedelta(minutes=m) for m in (15, 60, 240, 720)]

    def test_the_fifth_failure_gives_up_and_stamps_the_lookup_as_attempted(self, db):
        game = _game(db)
        for _ in range(4):
            es.record_failure(db, game, "hltb", RuntimeError("x"), now=NOW)
        outcome = es.record_failure(db, game, "hltb", RuntimeError("x"), now=NOW)
        assert outcome == "gave_up"
        assert game.hltb_enriched_at is not None
        assert game.hltb_next_attempt_at is None
        assert es.state(game) == "gave_up"

    def test_giving_up_on_igdb_records_that_nothing_matched(self, db):
        game = _game(db)
        for _ in range(es.MAX_ATTEMPTS):
            es.record_failure(db, game, "igdb", RuntimeError("x"), now=NOW)
        assert game.igdb_enriched_at is not None
        assert game.igdb_match_method == "none"

    def test_only_the_exception_class_is_stored_never_its_message(self, db):
        game = _game(db)
        es.record_failure(db, game, "igdb", ValueError("https://x?token=SECRET"), now=NOW)
        assert game.igdb_last_error == "ValueError"
        assert "SECRET" not in game.igdb_last_error

    def test_the_two_lookups_are_counted_separately(self, db):
        game = _game(db)
        es.record_failure(db, game, "igdb", RuntimeError("x"), now=NOW)
        assert game.hltb_attempts == 0


class TestRecordSuccess:
    def test_a_good_answer_clears_the_failure_state(self, db):
        game = _game(db)
        es.record_failure(db, game, "igdb", RuntimeError("x"), now=NOW)
        es.record_success(game, "igdb")
        assert (game.igdb_attempts, game.igdb_next_attempt_at, game.igdb_last_error) == (0, None, None)
        assert es.state(game) == "ok"


class TestIsDue:
    def test_a_game_that_never_failed_is_due(self, db):
        assert es.is_due(_game(db), "igdb", now=NOW)

    def test_a_game_waiting_for_its_next_attempt_is_not(self, db):
        game = _game(db)
        es.record_failure(db, game, "igdb", RuntimeError("x"), now=NOW)
        assert not es.is_due(game, "igdb", now=NOW + timedelta(minutes=14))
        assert es.is_due(game, "igdb", now=NOW + timedelta(minutes=15))


class TestState:
    def test_retrying_while_failures_are_recorded_and_the_lookup_is_pending(self, db):
        game = _game(db)
        es.record_failure(db, game, "hltb", RuntimeError("x"), now=NOW)
        assert es.state(game) == "retrying"

    def test_a_plain_no_match_is_not_a_failure(self, db):
        game = _game(db, igdb_enriched_at=NOW, hltb_enriched_at=NOW)
        assert es.state(game) == "ok"


class TestRetryNow:
    def test_a_game_that_gave_up_is_put_back_to_pending(self, db):
        game = _game(db)
        for _ in range(es.MAX_ATTEMPTS):
            es.record_failure(db, game, "hltb", RuntimeError("x"), now=NOW)
        # IGDB never settled either, so both are asked again.
        assert es.retry_now(db, game) == ["igdb", "hltb"]
        assert (game.hltb_attempts, game.hltb_last_error, game.hltb_next_attempt_at) == (0, None, None)
        assert game.hltb_enriched_at is None
        assert es.state(game) == "ok"

    def test_a_manual_igdb_match_survives_when_only_howlongtobeat_failed(self, db):
        game = _game(db, igdb_enriched_at=NOW, igdb_match_method="manual", igdb_id=77)
        for _ in range(es.MAX_ATTEMPTS):
            es.record_failure(db, game, "hltb", RuntimeError("x"), now=NOW)
        assert es.retry_now(db, game) == ["hltb"]
        assert game.igdb_enriched_at == NOW
        assert game.igdb_match_method == "manual"

    def test_a_hand_linked_howlongtobeat_match_survives_when_only_igdb_failed(self, db):
        game = _game(db, hltb_enriched_at=NOW, hltb_main=12.0)
        for _ in range(es.MAX_ATTEMPTS):
            es.record_failure(db, game, "igdb", RuntimeError("x"), now=NOW)
        assert es.retry_now(db, game) == ["igdb"]
        assert game.hltb_enriched_at == NOW
        assert game.hltb_main == 12.0

    def test_a_settled_no_match_is_left_alone_without_force(self, db):
        game = _game(db, hltb_enriched_at=NOW, igdb_enriched_at=NOW)
        assert es.retry_now(db, game) == []
        assert game.hltb_enriched_at == NOW

    def test_force_asks_both_again(self, db):
        game = _game(db, hltb_enriched_at=NOW, igdb_enriched_at=NOW)
        assert es.retry_now(db, game, force=True) == ["igdb", "hltb"]
        assert game.hltb_enriched_at is None and game.igdb_enriched_at is None


class TestStuckGames:
    def test_lists_retrying_gave_up_and_no_match_games_only(self, db):
        ok = _game(db, name="Fine", igdb_enriched_at=NOW, hltb_enriched_at=NOW, igdb_match_method="steam_appid", hltb_main=5.0)
        retrying = _game(db, name="Retrying")
        es.record_failure(db, retrying, "igdb", RuntimeError("x"), now=NOW)
        gave_up = _game(db, name="GaveUp")
        for _ in range(es.MAX_ATTEMPTS):
            es.record_failure(db, gave_up, "hltb", RuntimeError("x"), now=NOW)
        no_match = _game(db, name="NoMatch", igdb_enriched_at=NOW, hltb_enriched_at=NOW, igdb_match_method="none")
        make_user_game(db, make_user(db), no_match)
        # A catalog-only game with no match is nobody's loading problem.
        _game(db, name="CatalogOnly", igdb_enriched_at=NOW, hltb_enriched_at=NOW, igdb_match_method="none")
        rows = {r["name"]: r for r in es.stuck_games(db)}
        assert set(rows) == {"Retrying", "GaveUp", "NoMatch"}
        assert rows["Retrying"]["state"] == "retrying"
        assert rows["GaveUp"]["state"] == "gave_up"
        assert rows["NoMatch"]["state"] == "no_match"
        assert ok.id not in {r["id"] for r in rows.values()}
