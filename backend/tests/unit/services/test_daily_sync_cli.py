"""`next-game daily-sync status` backend lines: fixed words and counts only."""
from services import daily_sync_cli, scheduled_syncs


def test_status_says_when_nothing_has_run_yet(monkeypatch):
    monkeypatch.setattr(scheduled_syncs, "last_outcomes", lambda: {"xbox": None, "playstation": None})
    code, lines = daily_sync_cli.run(["status"])
    assert code == 0
    assert lines == ["xbox: no scheduled run recorded yet", "playstation: no scheduled run recorded yet"]


def test_status_prints_the_last_run_with_counts_only(monkeypatch):
    outcome = {"at": "2026-03-04T07:15:00+00:00", "queued": 1, "skipped": {}}
    skipped = {"at": "2026-03-04T07:30:00+00:00", "queued": 0, "skipped": {"psn_budget_busy": 1, "sign_in_failed": 2}}
    monkeypatch.setattr(scheduled_syncs, "last_outcomes", lambda: {"xbox": outcome, "playstation": skipped})
    _, lines = daily_sync_cli.run(["status"])
    assert lines == [
        "xbox: last run 2026-03-04 07:15 UTC, queued 1",
        "playstation: last run 2026-03-04 07:30 UTC, queued 0, skipped: psn_budget_busy 1, sign_in_failed 2",
    ]


def test_an_unknown_word_shows_the_usage():
    code, lines = daily_sync_cli.run(["frobnicate"])
    assert code == 2 and lines == [daily_sync_cli.USAGE]
