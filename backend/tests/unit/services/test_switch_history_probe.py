"""`next-game switch-history-probe`: asks Nintendo how far back its play history
goes, and prints only statuses, counts and dates. Every reply here is fake; no
test goes near a real Nintendo server."""
from datetime import date

import httpx
import pytest
import respx

import platforms
from models import PlatformAccount
from services import nintendo
from services import switch_history_probe as probe
from tests.conftest import make_user

TODAY = date(2026, 12, 24)


def _day(day: str, *games: tuple[str, str, int]) -> dict:
    return {
        "date": day,
        "players": [{"playedGames": [
            {"meta": {"applicationId": app_id, "title": title}, "playingTime": minutes}
            for app_id, title, minutes in games
        ]}],
    }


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
        return f"{path}|{params.get('date') or params.get('year', '')}-{params.get('month', '')}"


DAILY = nintendo.DAILY_SUMMARIES_PATH
MONTHLY = probe.MONTHLY_SUMMARY_PATH
MONTH_LIST = probe.MONTH_LIST_PATH


class TestSummariseDaily:
    def test_counts_days_games_and_minutes_without_titles(self):
        body = {"dailySummaries": [
            _day("2026-12-23", ("a", "Secret Game", 30), ("b", "Other", 20)),
            _day("2026-12-22", ("a", "Secret Game", 10)),
        ]}
        summary = probe.summarise_daily(body)
        assert summary.days == 2
        assert summary.games == 2
        assert summary.minutes == 60
        assert summary.oldest == date(2026, 12, 22)
        assert summary.newest == date(2026, 12, 23)

    def test_a_day_with_no_minutes_is_not_counted_as_data(self):
        body = {"dailySummaries": [_day("2026-12-23", ("a", "G", 0))]}
        assert probe.summarise_daily(body).oldest_with_play is None

    def test_oldest_day_with_play_skips_empty_days(self):
        body = {"dailySummaries": [_day("2026-12-23", ("a", "G", 5)), _day("2026-12-20")]}
        assert probe.summarise_daily(body).oldest_with_play == date(2026, 12, 23)

    def test_an_unexpected_shape_counts_as_nothing(self):
        assert probe.summarise_daily({"something": "else"}).minutes == 0
        assert probe.summarise_daily(None).days == 0


class TestSummariseMonthly:
    def test_reads_the_total_and_distinct_games(self):
        body = {"summary": {"playingTime": 600, "players": [
            {"summary": {"playedApps": [
                {"applicationId": "a", "playingTime": 400},
                {"applicationId": "b", "playingTime": 200},
            ]}},
        ]}}
        summary = probe.summarise_monthly(body)
        assert summary.minutes == 600
        assert summary.games == 2

    def test_adds_the_players_when_there_is_no_total(self):
        body = {"summary": {"players": [
            {"summary": {"playingTime": 100, "playedApps": [{"applicationId": "a"}]}},
            {"summary": {"playingTime": 50, "playedApps": [{"applicationId": "a"}]}},
        ]}}
        summary = probe.summarise_monthly(body)
        assert summary.minutes == 150
        assert summary.games == 1  # the same game on two players counts once

    def test_an_empty_summary_is_zero(self):
        summary = probe.summarise_monthly({"summary": {}})
        assert (summary.minutes, summary.games) == (0, 0)

    def test_no_body_is_zero(self):
        assert probe.summarise_monthly(None).minutes == 0


class TestSpread:
    def test_daily_dates_are_today_then_one_two_four_weeks_back(self):
        assert probe.daily_dates(TODAY) == [
            date(2026, 12, 24), date(2026, 12, 17), date(2026, 12, 10), date(2026, 11, 26),
        ]

    def test_fourteen_months_ending_with_this_one_across_a_year_boundary(self):
        months = probe.last_months(TODAY, 14)
        assert len(months) == 14
        assert months[0] == (2026, 12)
        assert months[-1] == (2025, 11)
        assert months[1] == (2026, 11)
        assert months[2] == (2026, 10)


class TestProbeConsole:
    def _run(self, fake):
        pauses: list[float] = []
        lines, found = probe.probe_console(fake, TODAY, pause=pauses.append)
        return lines, found, pauses

    def test_reports_each_ask_and_a_conclusion_with_the_oldest_date(self):
        fake = FakeNintendo({
            DAILY: probe.Reply(200, {"dailySummaries": [_day("2026-12-23", ("a", "Secret", 30))]}),
            MONTH_LIST: probe.Reply(200, {"available": [{"year": 2026, "month": 12}, {"year": 2026, "month": 11}]}),
            f"{MONTHLY}|2026-12": probe.Reply(200, {"summary": {"playingTime": 90, "players": []}}),
            f"{MONTHLY}|2026-11": probe.Reply(200, {"summary": {"playingTime": 45, "players": []}}),
        })
        lines, found, _ = self._run(fake)
        text = "\n".join(lines)
        assert "Secret" not in text
        assert "monthly 2026-12: answered 200" in text
        assert "monthly 2026-11: answered 200" in text
        assert "monthly 2025-11: nothing (HTTP 404)" in text
        assert found == "2026-11"

    def test_nothing_older_than_the_sync_gives_the_nothing_before_line(self):
        fake = FakeNintendo({
            DAILY: probe.Reply(200, {"dailySummaries": [_day("2026-12-23", ("a", "G", 30))]}),
        })
        lines, found, _ = self._run(fake)
        assert found == "2026-12-23"
        conclusion = probe.conclusion(found, checked_back_to="2025-11")
        assert conclusion == (
            "Conclusion: Nintendo returned data back to 2026-12-23 and nothing before it "
            "(asked back to 2025-11)."
        )

    def test_nothing_at_all(self):
        lines, found, _ = self._run(FakeNintendo({}))
        assert found is None
        assert probe.conclusion(found, checked_back_to="2025-11") == (
            "Conclusion: Nintendo returned no play data for any date asked (back to 2025-11)."
        )

    def test_an_empty_answer_is_named_empty_not_missing(self):
        fake = FakeNintendo({MONTH_LIST: probe.Reply(200, {"available": []})})
        lines, _, _ = self._run(fake)
        assert any(line.startswith("month list: answered 200, 0 months") for line in lines)

    def test_other_statuses_are_shown_as_they_are(self):
        fake = FakeNintendo({f"{MONTHLY}|2026-12": probe.Reply(status=400, body={"errorCode": "x"})})
        lines, _, _ = self._run(fake)
        assert "monthly 2026-12: nothing (HTTP 400)" in lines

    def test_a_dropped_connection_is_said_plainly(self):
        fake = FakeNintendo({f"{MONTHLY}|2026-12": probe.Reply(status=None, body=None)})
        lines, _, _ = self._run(fake)
        assert "monthly 2026-12: nothing (no answer)" in lines

    def test_it_pauses_between_every_ask(self):
        fake = FakeNintendo({})
        _, _, pauses = self._run(fake)
        assert len(pauses) == len(fake.asked) - 1
        assert all(p >= 1.0 for p in pauses)

    def test_a_date_that_changes_nothing_is_flagged(self):
        same = probe.Reply(200, {"dailySummaries": [_day("2026-12-23", ("a", "G", 30))]})
        lines, _, _ = self._run(FakeNintendo({DAILY: same}))
        assert any("ignored the date" in line for line in lines)

    def test_a_date_that_changes_the_answer_is_not_flagged(self):
        fake = FakeNintendo({
            DAILY: probe.Reply(200, {"dailySummaries": [_day("2026-12-23", ("a", "G", 30))]}),
            f"{DAILY}|2026-12-10-": probe.Reply(200, {"dailySummaries": [_day("2026-12-10", ("a", "G", 99))]}),
        })
        lines, _, _ = self._run(fake)
        assert not any("ignored the date" in line for line in lines)

    def test_never_asks_for_anything_but_reads(self):
        fake = FakeNintendo({})
        self._run(fake)
        assert {path for path, _ in fake.asked} <= {DAILY, MONTH_LIST, MONTHLY}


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

    @respx.mock
    def test_the_token_goes_in_the_header_only(self):
        route = respx.get(f"{nintendo.MOON_API_BASE}{DAILY}").mock(return_value=httpx.Response(200, json={}))
        nintendo.probe_get("secret-token", DAILY, {"deviceId": "d"})
        request = route.calls.last.request
        assert request.headers["Authorization"] == "Bearer secret-token"
        assert "secret-token" not in str(request.url)


class TestRun:
    def _account(self, db, **kwargs):
        user = make_user(db)
        db.add(PlatformAccount(user_id=user.id, platform=platforms.SWITCH, platform_user_id="na-1",
                               oauth_token=kwargs.get("token", "session-token")))
        db.commit()

    def test_no_switch_link_says_so(self, db):
        make_user(db)
        code, lines = probe.run(db, today=TODAY, pause=lambda s: None)
        assert code == 1
        assert lines == ["No Nintendo Switch account is linked. Link it in Settings first."]

    def test_no_paired_console_says_so(self, db, monkeypatch):
        self._account(db)
        monkeypatch.setattr(nintendo, "mint_moon_token", lambda *a, **k: "moon-token")
        monkeypatch.setattr(nintendo, "probe_get", lambda *a, **k: probe.Reply(200, {"ownedDevices": []}))
        code, lines = probe.run(db, today=TODAY, pause=lambda s: None)
        assert code == 1
        assert lines == ["Nintendo reports no paired Switch console for this account."]

    def test_a_sign_in_that_no_longer_works_says_so(self, db, monkeypatch):
        self._account(db)

        def refuse(*a, **k):
            raise nintendo.NintendoAuthenticationError("raw detail that must not be shown")

        monkeypatch.setattr(nintendo, "mint_moon_token", refuse)
        code, lines = probe.run(db, today=TODAY, pause=lambda s: None)
        assert code == 1
        assert "raw detail" not in " ".join(lines)
        assert "link" in lines[0].lower()

    def test_a_full_run_prints_no_ids_titles_or_tokens_and_writes_nothing(self, db, monkeypatch):
        self._account(db)
        monkeypatch.setattr(nintendo, "mint_moon_token", lambda *a, **k: "moon-token-xyz")

        def fake_get(token, path, params, **kw):
            assert token == "moon-token-xyz"
            if path == nintendo.OWNED_DEVICES_PATH:
                return probe.Reply(200, {"ownedDevices": [{"deviceId": "DEVICE-ID-123"}]})
            if path == DAILY:
                return probe.Reply(200, {"dailySummaries": [_day("2026-12-23", ("APP-ID-9", "Secret Title", 30))]})
            return probe.Reply(404, None)

        monkeypatch.setattr(nintendo, "probe_get", fake_get)
        before = db.query(PlatformAccount).count()
        code, lines = probe.run(db, today=TODAY, pause=lambda s: None)
        text = "\n".join(lines)
        assert code == 0
        for secret in ("DEVICE-ID-123", "APP-ID-9", "Secret Title", "moon-token-xyz", "session-token", "na-1"):
            assert secret not in text
        assert lines[-1].startswith("Conclusion: Nintendo returned data back to 2026-12-23")
        assert db.query(PlatformAccount).count() == before
        assert not db.new and not db.dirty
