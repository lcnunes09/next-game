"""`next-game debug switch-history`: asks Nintendo how far back its play history
goes, and prints only statuses, counts and dates. Every reply here is fake; no
test goes near a real Nintendo server."""
from datetime import date

import httpx
import pytest
import respx

import platforms
from services.rate_limiter import RateLimitTimeout
from models import PlatformAccount
from services import nintendo
from services import switch_history_probe as probe
from tests.conftest import make_user

TODAY = date(2026, 12, 24)


pytestmark = pytest.mark.usefixtures("open_nintendo_calls")


def _day(day: str, *games: tuple[str, str, int]) -> dict:
    return {
        "date": day,
        "players": [{"playedGames": [
            {"meta": {"applicationId": app_id, "title": title}, "playingTime": minutes}
            for app_id, title, minutes in games
        ]}],
    }


def _month(*days: tuple[str, int, dict]) -> dict:
    """A monthly reply in the shape Nintendo's own app data has: per-day totals
    and a `games` object keyed by game id (a trimmed, anonymised copy of the
    open-source client's recorded reply)."""
    return {"summary": {
        "overall": {
            "stat": {"totalDays": len(days), "averageTime": 1},
            "dailyStats": [{"date": d, "totalTime": t, "games": g} for d, t, g in days],
            "ranking": [{"position": "UP", "stat": {"meta": {"applicationId": "RANK-ID", "title": "Ranked Title"}}}],
        },
        "players": [{"profile": {"playerId": "PLAYER-ID", "nickname": "Nick"},
                     "summary": {"dailyStats": [], "ranking": []}}],
    }}


class FakeNintendo:
    """Answers each (path, params) with a canned reply, and remembers every ask."""

    def __init__(self, replies: dict):
        self.replies = replies
        self.asked: list[tuple[str, dict]] = []

    def __call__(self, path: str, params: dict) -> probe.Reply:
        self.asked.append((path, dict(params)))
        for key in (self._key(path, params), path):
            if key in self.replies:
                return self.replies[key]
        return probe.Reply(status=404, body=None)

    @staticmethod
    def _key(path: str, params: dict) -> str:
        return f"{path}|{params.get('year', '')}-{params.get('month', '')}"


DAILY = nintendo.DAILY_SUMMARIES_PATH
MONTHLY = probe.MONTHLY_SUMMARY_PATH
MONTH_LIST = probe.MONTH_LIST_PATH
NOV_2025 = _month(("2025-11-01", 0, {}), ("2025-11-02", 15, {"GAME-A": {"totalTime": 10}, "GAME-B": {"totalTime": 5}}))


class TestSummariseDaily:
    def test_counts_days_games_and_minutes_without_titles(self):
        body = {"dailySummaries": [
            _day("2026-12-23", ("a", "Secret Game", 30), ("b", "Other", 20)),
            _day("2026-12-22", ("a", "Secret Game", 10)),
        ]}
        summary = probe.summarise_daily(body)
        assert (summary.days, summary.games, summary.minutes) == (2, 2, 60)
        assert summary.oldest == date(2026, 12, 22)
        assert summary.newest == date(2026, 12, 23)

    def test_a_day_with_no_minutes_is_not_counted_as_data(self):
        body = {"dailySummaries": [_day("2026-12-23", ("a", "G", 0))]}
        assert probe.summarise_daily(body).oldest_with_play is None

    def test_oldest_day_with_play_skips_empty_days(self):
        body = {"dailySummaries": [_day("2026-12-23", ("a", "G", 5)), _day("2026-12-20")]}
        assert probe.summarise_daily(body).oldest_with_play == date(2026, 12, 23)

    def test_an_unexpected_shape_is_unreadable_not_empty(self):
        assert probe.summarise_daily({"something": "else"}).readable is False
        assert probe.summarise_daily(None).readable is False

    def test_an_empty_list_is_readable(self):
        assert probe.summarise_daily({"dailySummaries": []}).readable is True


class TestSummariseMonthly:
    def test_reads_minutes_games_and_the_oldest_day_played(self):
        summary = probe.summarise_monthly(NOV_2025)
        assert summary.readable
        assert summary.minutes == 15
        assert summary.games == 2
        assert summary.oldest_with_play == date(2025, 11, 2)

    def test_a_month_with_no_play_is_readable_and_zero(self):
        summary = probe.summarise_monthly(_month(("2025-11-01", 0, {})))
        assert summary.readable
        assert (summary.minutes, summary.games, summary.oldest_with_play) == (0, 0, None)

    def test_the_old_guessed_shape_is_not_read_as_empty(self):
        guessed = {"summary": {"playingTime": 600, "players": []}}
        assert probe.summarise_monthly(guessed).readable is False

    def test_no_body_is_unreadable(self):
        assert probe.summarise_monthly(None).readable is False


class TestLastMonths:
    def test_fourteen_months_ending_with_this_one_across_a_year_boundary(self):
        months = probe.last_months(TODAY, 14)
        assert len(months) == 14
        assert months[0] == (2026, 12)
        assert months[2] == (2026, 10)
        assert months[-1] == (2025, 11)


class TestProbeConsole:
    def _run(self, fake):
        pauses: list[float] = []
        result = probe.probe_console(fake, TODAY, pause=pauses.append)
        return result, pauses

    def test_a_real_shaped_month_is_found_and_never_names_games(self):
        fake = FakeNintendo({
            DAILY: probe.Reply(200, {"dailySummaries": [_day("2026-12-23", ("a", "Secret", 30))]}),
            MONTH_LIST: probe.Reply(200, {"available": [{"year": 2026, "month": 12}, {"year": 2025, "month": 11}]}),
            f"{MONTHLY}|2025-11": probe.Reply(200, NOV_2025),
        })
        result, _ = self._run(fake)
        text = "\n".join(result.lines)
        assert "monthly 2025-11: answered 200, 2 games, 15 minutes" in result.lines
        assert "month list: answered 200, 2 months, oldest 2025-11" in result.lines
        assert result.found == "2025-11-02"
        assert result.listed_oldest == "2025-11"
        for hidden in ("Secret", "GAME-A", "RANK-ID", "Ranked Title", "PLAYER-ID", "Nick"):
            assert hidden not in text

    def test_the_daily_endpoint_is_asked_once_and_without_a_date(self):
        fake = FakeNintendo({})
        self._run(fake)
        daily_asks = [params for path, params in fake.asked if path == DAILY]
        assert daily_asks == [{}]

    def test_the_daily_line_says_it_only_covers_recent_days(self):
        result, _ = self._run(FakeNintendo({}))
        assert result.lines[0].startswith("daily (recent days only")

    def test_an_empty_month_is_empty_and_a_missing_one_names_its_status(self):
        fake = FakeNintendo({f"{MONTHLY}|2026-12": probe.Reply(200, _month(("2026-12-01", 0, {})))})
        result, _ = self._run(fake)
        assert "monthly 2026-12: answered 200, empty" in result.lines
        assert "monthly 2026-11: nothing (HTTP 404)" in result.lines

    def test_other_statuses_and_dropped_connections_are_shown_plainly(self):
        fake = FakeNintendo({
            f"{MONTHLY}|2026-12": probe.Reply(status=400, body={"errorCode": "x"}),
            f"{MONTHLY}|2026-11": probe.Reply(status=None, body=None),
        })
        result, _ = self._run(fake)
        assert "monthly 2026-12: nothing (HTTP 400)" in result.lines
        assert "monthly 2026-11: nothing (no answer)" in result.lines

    def test_an_unknown_shape_is_unreadable_and_counted(self):
        fake = FakeNintendo({f"{MONTHLY}|2026-12": probe.Reply(200, {"summary": {"playingTime": 5}})})
        result, _ = self._run(fake)
        assert "monthly 2026-12: answered 200, unreadable (a reply this check cannot read)" in result.lines
        assert result.unreadable == 1

    def test_a_non_json_200_is_unreadable_not_empty(self):
        fake = FakeNintendo({f"{MONTHLY}|2026-12": probe.Reply(200, None)})
        result, _ = self._run(fake)
        assert any("2026-12: answered 200, unreadable" in line for line in result.lines)

    def test_an_empty_month_list_is_said_so(self):
        result, _ = self._run(FakeNintendo({MONTH_LIST: probe.Reply(200, {"available": []})}))
        assert "month list: answered 200, 0 months" in result.lines

    def test_it_pauses_between_every_ask(self):
        fake = FakeNintendo({})
        _, pauses = self._run(fake)
        assert len(pauses) == len(fake.asked) - 1
        assert all(p >= 1.0 for p in pauses)

    def test_never_asks_for_anything_but_reads(self):
        fake = FakeNintendo({})
        self._run(fake)
        assert {path for path, _ in fake.asked} <= {DAILY, MONTH_LIST, MONTHLY}


class TestConclusion:
    def test_data_back_to_a_date_with_nothing_older(self):
        assert probe.conclusion("2025-12-03", checked_back_to="2025-11") == (
            "Conclusion: Nintendo returned data back to 2025-12-03 and nothing older (asked back to 2025-11)."
        )

    def test_data_in_the_oldest_month_asked_may_go_further(self):
        text = probe.conclusion("2025-11-02", checked_back_to="2025-11")
        assert "the oldest month asked" in text and "may be more" in text

    def test_no_data_at_all(self):
        assert probe.conclusion(None, checked_back_to="2025-11") == (
            "Conclusion: Nintendo returned no play data in the months asked (back to 2025-11)."
        )

    @pytest.mark.parametrize("answer", [probe.Reply(404, None), probe.Reply(403, None), probe.Reply(None, None)])
    def test_every_month_failing_is_unknown_not_no_data(self, answer):
        result, _ = TestProbeConsole()._run(FakeNintendo({MONTHLY: answer}))
        assert result.months_answered == 0
        text = probe.conclusion(result.found, checked_back_to="2025-11", months_answered=result.months_answered)
        assert text.startswith("Conclusion: unknown.")
        assert "no play data" not in text

    def test_months_that_answered_empty_do_say_no_data(self):
        empty = probe.Reply(200, _month(("2026-12-01", 0, {})))
        result, _ = TestProbeConsole()._run(FakeNintendo({MONTHLY: empty}))
        assert result.months_answered == 14
        text = probe.conclusion(result.found, checked_back_to="2025-11", months_answered=result.months_answered)
        assert text.startswith("Conclusion: Nintendo returned no play data in the months asked")

    def test_recent_days_with_no_monthly_answer_is_unknown_for_older_history(self):
        text = probe.conclusion("2026-12-20", checked_back_to="2025-11", months_answered=0)
        assert text.startswith("Conclusion: unknown.") and "recent days back to 2026-12-20" in text

    def test_unreadable_replies_with_no_data_is_unknown_not_no_data(self):
        text = probe.conclusion(None, checked_back_to="2025-11", unreadable=3)
        assert text.startswith("Conclusion: unknown.")
        assert "no play data" not in text

    def test_unreadable_replies_with_some_data_says_there_may_be_more(self):
        text = probe.conclusion("2026-02-01", checked_back_to="2025-11", unreadable=2)
        assert "data back to 2026-02-01" in text and "may be more" in text

    def test_a_longer_month_list_is_mentioned(self):
        text = probe.conclusion("2026-02-01", checked_back_to="2025-11", listed_oldest="2024-05")
        assert "month list reaches back to 2024-05" in text

    def test_a_month_list_no_older_than_the_data_is_not_repeated(self):
        text = probe.conclusion("2026-02-01", checked_back_to="2025-11", listed_oldest="2026-02")
        assert "month list" not in text


class TestProbeGet:
    """The real call, with Nintendo's server faked: it must hand back the
    status instead of raising, and never keep or print the body."""

    @respx.mock
    def test_a_404_comes_back_as_a_status(self):
        respx.get(f"{nintendo.MOON_API_BASE}{DAILY}").mock(return_value=httpx.Response(404))
        reply = nintendo.probe_get("tok", DAILY, {"deviceId": "d"})
        assert reply.status == 404
        assert reply.body is None

    @respx.mock
    def test_a_good_answer_carries_its_json(self):
        respx.get(f"{nintendo.MOON_API_BASE}{DAILY}").mock(
            return_value=httpx.Response(200, json={"dailySummaries": []})
        )
        reply = nintendo.probe_get("tok", DAILY, {"deviceId": "d"})
        assert reply.status == 200
        assert reply.body == {"dailySummaries": []}

    @respx.mock
    def test_a_network_failure_has_no_status(self):
        respx.get(f"{nintendo.MOON_API_BASE}{DAILY}").mock(side_effect=httpx.ConnectError("boom"))
        reply = nintendo.probe_get("tok", DAILY, {})
        assert reply.status is None

    def test_a_wait_for_a_request_slot_that_times_out_is_not_a_crash(self, monkeypatch):
        def too_slow(*a, **k):
            raise RateLimitTimeout("nintendo_moon")

        monkeypatch.setattr(nintendo, "_call", too_slow)
        assert nintendo.probe_get("tok", DAILY, {}).status is None

    @respx.mock
    def test_a_reply_that_is_not_json_has_a_status_and_no_body(self):
        respx.get(f"{nintendo.MOON_API_BASE}{DAILY}").mock(return_value=httpx.Response(200, text="maintenance"))
        reply = nintendo.probe_get("tok", DAILY, {})
        assert (reply.status, reply.body) == (200, None)

    @respx.mock
    def test_the_token_goes_in_the_header_only(self):
        route = respx.get(f"{nintendo.MOON_API_BASE}{DAILY}").mock(return_value=httpx.Response(200, json={}))
        nintendo.probe_get("secret-token", DAILY, {"deviceId": "d"})
        request = route.calls.last.request
        assert request.headers["Authorization"] == "Bearer secret-token"
        assert "secret-token" not in str(request.url)


class TestRun:
    def _account(self, db):
        user = make_user(db)
        db.add(PlatformAccount(user_id=user.id, platform=platforms.SWITCH, platform_user_id="na-1",
                               oauth_token="session-token"))
        db.commit()

    def _go(self, db):
        return probe.run(db, today=TODAY, pause=lambda s: None)

    def test_no_switch_link_says_so(self, db):
        make_user(db)
        assert self._go(db) == (1, ["No Nintendo Switch account is linked. Link it in Settings first."])

    def test_no_paired_console_says_so(self, db, monkeypatch):
        self._account(db)
        monkeypatch.setattr(nintendo, "mint_moon_token", lambda *a, **k: "moon-token")
        monkeypatch.setattr(nintendo, "probe_get", lambda *a, **k: probe.Reply(200, {"ownedDevices": []}))
        assert self._go(db) == (1, ["Nintendo reports no paired Switch console for this account."])

    def test_a_refused_console_list_says_its_status_not_no_console(self, db, monkeypatch):
        self._account(db)
        monkeypatch.setattr(nintendo, "mint_moon_token", lambda *a, **k: "moon-token")
        monkeypatch.setattr(nintendo, "probe_get", lambda *a, **k: probe.Reply(400, None))
        code, lines = self._go(db)
        assert code == 1
        assert "HTTP 400" in lines[0] and "no paired" not in lines[0]

    def test_a_console_list_in_an_unknown_shape_is_not_no_console(self, db, monkeypatch):
        self._account(db)
        monkeypatch.setattr(nintendo, "mint_moon_token", lambda *a, **k: "moon-token")
        monkeypatch.setattr(nintendo, "probe_get", lambda *a, **k: probe.Reply(200, {"x": 1}))
        code, lines = self._go(db)
        assert code == 1 and "cannot read" in lines[0]

    def _auth_failure(self, cause):
        exc = nintendo.NintendoAuthenticationError("raw detail that must not be shown")
        exc.__cause__ = cause
        return exc

    def test_a_refused_sign_in_says_to_link_again(self, db, monkeypatch):
        self._account(db)
        refused = httpx.HTTPStatusError("x", request=httpx.Request("POST", "https://x"),
                                        response=httpx.Response(401))

        def refuse(*a, **k):
            raise self._auth_failure(refused)

        monkeypatch.setattr(nintendo, "mint_moon_token", refuse)
        code, lines = self._go(db)
        assert code == 1
        assert "raw detail" not in " ".join(lines)
        assert "Link the Switch account again" in lines[0]

    def test_a_dropped_connection_while_signing_in_is_not_a_sign_in_problem(self, db, monkeypatch):
        self._account(db)

        def drop(*a, **k):
            raise self._auth_failure(httpx.ConnectError("boom"))

        monkeypatch.setattr(nintendo, "mint_moon_token", drop)
        code, lines = self._go(db)
        assert code == 1
        assert "could not be reached" in lines[0] and "Link" not in lines[0]

    def test_a_slow_request_budget_while_signing_in_says_try_again(self, db, monkeypatch):
        self._account(db)

        def slow(*a, **k):
            raise RateLimitTimeout("nintendo_moon")

        monkeypatch.setattr(nintendo, "mint_moon_token", slow)
        assert "could not be reached" in self._go(db)[1][0]

    def test_a_request_held_back_while_signing_in_says_not_reached(self, db, monkeypatch):
        self._account(db)

        def held_back(*a, **k):
            raise nintendo.NintendoRequestRejectedError("held back")

        monkeypatch.setattr(nintendo, "mint_moon_token", held_back)
        code, lines = self._go(db)
        assert code == 1
        assert "could not be reached" in lines[0]

    def test_asks_held_back_part_way_make_the_conclusion_unknown_not_no_data(self, db, monkeypatch):
        self._account(db)
        monkeypatch.setattr(nintendo, "mint_moon_token", lambda *a, **k: "moon-token-xyz")
        asked = {"monthly": 0}

        def held_after_two(token, path, params, **kw):
            if path == nintendo.OWNED_DEVICES_PATH:
                return probe.Reply(200, {"ownedDevices": [{"deviceId": "D"}]})
            if path == DAILY:
                return probe.Reply(200, {"dailySummaries": []})
            if path == MONTHLY:
                asked["monthly"] += 1
                if asked["monthly"] > 2:
                    return probe.Reply(None)
                return probe.Reply(200, {"summary": {"playingTime": 0}, "devices": []})
            return probe.Reply(404, None)

        monkeypatch.setattr(nintendo, "probe_get", held_after_two)
        code, lines = self._go(db)
        assert code == 0
        assert lines[-1].startswith("Conclusion: unknown.")
        assert "no play data" not in lines[-1]

    def _fake_get(self, monthly_body):
        def fake_get(token, path, params, **kw):
            assert token == "moon-token-xyz"
            if path == nintendo.OWNED_DEVICES_PATH:
                return probe.Reply(200, {"ownedDevices": [{"deviceId": "DEVICE-ID-123"}]})
            if path == DAILY:
                return probe.Reply(200, {"dailySummaries": [_day("2026-12-23", ("APP-ID-9", "Secret Title", 30))]})
            if path == MONTHLY and (params["year"], params["month"]) == (2025, 12):
                return probe.Reply(200, monthly_body)
            return probe.Reply(404, None)
        return fake_get

    def test_a_full_run_prints_no_ids_titles_or_tokens_and_writes_nothing(self, db, monkeypatch):
        self._account(db)
        monkeypatch.setattr(nintendo, "mint_moon_token", lambda *a, **k: "moon-token-xyz")
        month = _month(("2025-12-05", 20, {"APP-ID-9": {"totalTime": 20}}))
        monkeypatch.setattr(nintendo, "probe_get", self._fake_get(month))
        before = db.query(PlatformAccount).count()
        code, lines = self._go(db)
        text = "\n".join(lines)
        assert code == 0
        for secret in ("DEVICE-ID-123", "APP-ID-9", "Secret Title", "moon-token-xyz", "session-token", "na-1",
                       "RANK-ID", "Ranked Title", "PLAYER-ID", "Nick"):
            assert secret not in text
        assert lines[-1].startswith("Conclusion: Nintendo returned data back to 2025-12-05 and nothing older")
        assert db.query(PlatformAccount).count() == before
        assert not db.new and not db.dirty

    def test_unreadable_months_make_the_conclusion_unknown_when_nothing_else_was_found(self, db, monkeypatch):
        self._account(db)
        monkeypatch.setattr(nintendo, "mint_moon_token", lambda *a, **k: "moon-token-xyz")
        inner = self._fake_get({"summary": {"playingTime": 5}})

        def only_old(token, path, params, **kw):
            reply = inner(token, path, params)
            return probe.Reply(200, {"dailySummaries": []}) if path == DAILY else reply

        monkeypatch.setattr(nintendo, "probe_get", only_old)
        code, lines = self._go(db)
        assert code == 0
        assert lines[-1].startswith("Conclusion: unknown.")
