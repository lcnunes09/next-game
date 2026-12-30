"""`next-game data enrichment status|retry`: see which games are stuck loading their
details, and start one over. specs/enrichment-retry.md"""
from datetime import datetime, timezone
from unittest.mock import patch

from services import enrichment_cli as cli
from services import enrichment_state as es
from services.rate_limiter import RateLimitTimeout
from tests.conftest import make_game, make_user, make_user_game


def _pending(db, name, **kw):
    kw.setdefault("steam_appid", None)
    kw.setdefault("igdb_enriched_at", None)
    return make_game(db, name=name, **kw)


def _gave_up(db, name):
    game = _pending(db, name)
    for _ in range(es.MAX_ATTEMPTS):
        es.record_failure(db, game, "hltb", RuntimeError("secret-token-abc"))
    return game


class TestStatus:
    def test_says_so_when_nothing_is_stuck(self, db):
        code, lines = cli.run(["status"], db)
        assert code == 0
        assert any("No game is stuck" in l for l in lines)

    def test_counts_first_then_one_line_per_game(self, db):
        retrying = _pending(db, "Slow One")
        es.record_failure(db, retrying, "igdb", RuntimeError("x"))
        _gave_up(db, "Hopeless One")
        code, lines = cli.run(["status"], db)
        text = "\n".join(lines)
        assert code == 0
        assert "1 retrying" in lines[0] and "1 gave up" in lines[0]
        assert "Slow One" in text and "Hopeless One" in text
        assert "retrying" in text and "gave up" in text

    def test_lists_an_owned_game_with_no_igdb_match(self, db):
        game = _pending(db, "Unreleased Thing", igdb_enriched_at=datetime.now(timezone.utc), igdb_match_method="none")
        make_user_game(db, make_user(db), game)
        _, lines = cli.run(["status"], db)
        assert any("Unreleased Thing" in l and "no match" in l for l in lines)

    def test_shows_the_error_class_and_never_a_message_or_secret(self, db):
        _gave_up(db, "Hopeless One")
        _, lines = cli.run(["status"], db)
        text = "\n".join(lines)
        assert "RuntimeError" in text
        assert "secret-token-abc" not in text


class TestRetry:
    def test_needs_a_game(self, db):
        code, lines = cli.run(["retry"], db)
        assert code == 2 and "usage" in lines[0].lower()

    def test_unknown_game(self, db):
        code, lines = cli.run(["retry", "Nope"], db)
        assert code == 1 and "No game" in lines[0]

    def test_several_matches_are_listed_and_nothing_changes(self, db):
        a = _gave_up(db, "Grand Quest")
        _gave_up(db, "Grand Quest II")
        code, lines = cli.run(["retry", "grand"], db)
        assert code == 2
        assert any("more than one" in l.lower() for l in lines)
        db.refresh(a)
        assert a.hltb_attempts == es.MAX_ATTEMPTS

    def test_an_exact_name_wins_over_a_longer_one(self, db):
        a = _gave_up(db, "Grand Quest")
        _gave_up(db, "Grand Quest II")
        with patch.object(cli, "_lookup_now", return_value=["IGDB: matched", "HowLongToBeat: matched"]):
            code, _ = cli.run(["retry", "Grand Quest"], db)
        assert code == 0
        db.refresh(a)
        assert a.hltb_attempts == 0

    def test_by_the_number_status_shows(self, db):
        game = _gave_up(db, "Hopeless One")
        with patch.object(cli, "_lookup_now", return_value=["IGDB: matched"]):
            code, lines = cli.run(["retry", str(game.id)], db)
        assert code == 0
        assert any("Hopeless One" in l for l in lines)

    def test_resets_the_game_then_prints_what_each_lookup_said(self, db):
        game = _gave_up(db, "Hopeless One")
        with patch.object(cli, "_lookup_now", return_value=["IGDB: no match found", "HowLongToBeat: found times"]):
            code, lines = cli.run(["retry", "hopeless"], db)
        assert code == 0
        db.refresh(game)
        assert (game.hltb_attempts, game.hltb_last_error) == (0, None)
        assert "IGDB: no match found" in lines and "HowLongToBeat: found times" in lines

    def test_retry_all_resets_gave_up_games_and_leaves_no_match_alone(self, db):
        a = _gave_up(db, "Failed One")
        b = _gave_up(db, "Failed Two")
        no_match = _pending(db, "No Match", igdb_enriched_at=datetime.now(timezone.utc), igdb_match_method="none")
        make_user_game(db, make_user(db), no_match)
        with patch.object(cli, "_clear_cooldown") as mock_clear:
            code, lines = cli.run(["retry", "--all"], db)
        assert code == 0
        assert "Reset 2 gave-up games." in lines[0]
        db.refresh(a)
        db.refresh(b)
        db.refresh(no_match)
        assert (a.hltb_attempts, a.hltb_last_error) == (0, None)
        assert (b.hltb_attempts, b.hltb_last_error) == (0, None)
        assert no_match.igdb_match_method == "none"
        assert mock_clear.call_count == 2

    def test_retry_all_reports_when_none_gave_up(self, db):
        code, lines = cli.run(["retry", "--all"], db)
        assert code == 0
        assert lines == ["No gave-up games to retry."]


class TestLookupNow:
    def test_reports_each_outcome_without_a_message(self, db, monkeypatch):
        import api.hltb
        import api.igdb

        game = _pending(db, "Probe")

        async def boom(*a, **k):
            raise RuntimeError("https://x?key=SECRET")

        async def limited(*a, **k):
            raise RateLimitTimeout("busy")

        monkeypatch.setattr(api.igdb, "enrich_game", boom)
        monkeypatch.setattr(api.hltb, "enrich_game_hltb", limited)
        lines = cli._lookup_now(db, game)
        text = "\n".join(lines)
        assert "IGDB: failed (RuntimeError)" in text
        assert "HowLongToBeat: busy" in text
        assert "SECRET" not in text
        db.refresh(game)
        assert game.igdb_attempts == 1  # a real failure is counted like any other
        assert game.hltb_attempts == 0
