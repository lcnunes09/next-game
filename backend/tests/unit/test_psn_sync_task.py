"""
The PSN sync task's actual logic — `run_psn_sync`, not the Celery-decorated
wrapper around it, which becomes unreachable under the test stub the same way
`enrich_igdb_task` was (see tests/unit/tasks/test_igdb_enrichment_batch.py).

The one behaviour worth stating plainly: this task is never in
celery_app.py's beat_schedule, and nothing here should assume it runs on any
schedule at all — every path is exercised by calling it directly, exactly the
way a manual "sync now" trigger would.
"""
from datetime import datetime, timedelta, timezone

import pytest

import platforms
from models import PlatformAccount
from services import sync_state
from tasks.sync_tasks import run_psn_sync
from tests.conftest import make_user


def _account(db, user, **kwargs):
    defaults = dict(
        user_id=user.id, platform=platforms.PLAYSTATION,
        platform_user_id="abc123", oauth_token="fake-npsso",
    )
    defaults.update(kwargs)
    account = PlatformAccount(**defaults)
    db.add(account)
    db.commit()
    db.refresh(account)
    return account


class TestSkipConditions:
    def test_no_account_is_skipped_not_an_error(self, db):
        assert run_psn_sync(db, None) == {"skipped": "no_psn_account_linked"}

    def test_an_account_with_no_token_is_skipped(self, db):
        user = make_user(db)
        account = _account(db, user, oauth_token=None)

        assert run_psn_sync(db, account) == {"skipped": "psn_account_has_no_token"}

    def test_a_sync_already_in_progress_is_skipped(self, db):
        user = make_user(db)
        account = _account(db, user, sync_started_at=datetime.now(timezone.utc))

        assert run_psn_sync(db, account) == {"skipped": "sync_already_in_progress"}

    def test_a_stale_in_progress_flag_does_not_block_a_new_sync(self, db, monkeypatch):
        """A sync that crashed without clearing sync_started_at must not wedge
        every future sync forever."""
        user = make_user(db)
        stale = datetime.now(timezone.utc) - timedelta(hours=3)
        account = _account(db, user, sync_started_at=stale)

        monkeypatch.setattr("services.psn.fetch_library", lambda token: {"titles": []})
        monkeypatch.setattr("services.psn_sync.import_library", lambda db_, user_, titles: {"imported": 0})

        result = run_psn_sync(db, account)

        assert "skipped" not in result


class TestSuccessfulSync:
    def test_imports_and_records_last_sync_at(self, db, monkeypatch):
        user = make_user(db)
        account = _account(db, user)

        monkeypatch.setattr("services.psn.fetch_library", lambda token: {"titles": ["fake-title"]})
        monkeypatch.setattr(
            "services.psn_sync.import_library",
            lambda db_, user_, titles: {"imported": len(titles), "failed": 0},
        )

        result = run_psn_sync(db, account)

        assert result == {"imported": 1, "failed": 0}
        db.refresh(account)
        assert account.last_sync_at is not None
        assert account.sync_last_error is None
        assert account.sync_started_at is None  # cleared, not left set

    def test_the_stored_npsso_is_what_gets_used(self, db, monkeypatch):
        user = make_user(db)
        account = _account(db, user, oauth_token="the-real-npsso-value")
        seen = []

        monkeypatch.setattr("services.psn.fetch_library", lambda token: seen.append(token) or {"titles": []})
        monkeypatch.setattr("services.psn_sync.import_library", lambda db_, user_, titles: {"imported": 0})

        run_psn_sync(db, account)

        assert seen == ["the-real-npsso-value"]

    def test_forwards_trophy_level_to_import_library(self, db, monkeypatch):
        user = make_user(db)
        account = _account(db, user)
        captured = {}

        def fake_import(db_, user_, titles, *, trophy_level=None):
            captured["trophy_level"] = trophy_level
            return {"imported": len(titles), "failed": 0}

        monkeypatch.setattr(
            "services.psn.fetch_library",
            lambda token: {"titles": ["fake-title"], "trophy_level": 312},
        )
        monkeypatch.setattr("services.psn_sync.import_library", fake_import)

        run_psn_sync(db, account)

        assert captured["trophy_level"] == 312


class TestDetailsEnrichment:
    def test_a_successful_sync_starts_game_details_loading(self, db, monkeypatch):
        user = make_user(db)
        account = _account(db, user)
        kicks = []
        monkeypatch.setattr("services.psn.fetch_library", lambda token: {"titles": []})
        monkeypatch.setattr("services.psn_sync.import_library", lambda db_, user_, titles: {"imported": 0})
        # Patched in the imported function's own globals: other tests reload tasks.sync_tasks.
        monkeypatch.setitem(run_psn_sync.__globals__, "kick_details_enrichment", lambda: kicks.append(1))

        run_psn_sync(db, account)

        assert kicks == [1]

    def test_a_failed_sync_does_not(self, db, monkeypatch):
        user = make_user(db)
        account = _account(db, user)
        kicks = []
        monkeypatch.setattr("services.psn.fetch_library", lambda token: (_ for _ in ()).throw(RuntimeError()))
        # Patched in the imported function's own globals: other tests reload tasks.sync_tasks.
        monkeypatch.setitem(run_psn_sync.__globals__, "kick_details_enrichment", lambda: kicks.append(1))

        run_psn_sync(db, account)

        assert kicks == []


class TestAuthExpired:
    def test_an_expired_npsso_is_reported_distinctly(self, db, monkeypatch):
        from services.psn import PSNAuthenticationError

        user = make_user(db)
        account = _account(db, user)

        def raise_expired(token):
            raise PSNAuthenticationError("expired")

        monkeypatch.setattr("services.psn.fetch_library", raise_expired)

        result = run_psn_sync(db, account)

        assert result == {"error": "auth_expired"}
        db.refresh(account)
        assert account.sync_last_error == "expired"
        assert account.sync_started_at is None


class TestFailuresThatAreNotASignInFailure:
    """A budget stop, a slow-down from Sony or an outage must leave the account signed in,
    so the daily sync stays on (specs/platform-call-safety.md, Phase 2)."""

    @pytest.mark.parametrize("error_name,code,message_name", [
        ("PSNThrottled", "throttled", "PSN_THROTTLED"),
        ("PSNBudgetStopped", "budget_stopped", "PSN_BUDGET_STOPPED"),
        ("PSNUnavailable", "unavailable", "PSN_UNAVAILABLE"),
    ])
    def test_the_account_is_left_signed_in(self, db, monkeypatch, error_name, code, message_name):
        from services import psn, sync_messages
        from services.sync_status import SYNC_FAILED, classify_error

        user = make_user(db)
        account = _account(db, user)
        message = getattr(sync_messages, message_name)

        def stop(token):
            raise getattr(psn, error_name)(message)

        monkeypatch.setattr("services.psn.fetch_library", stop)

        result = run_psn_sync(db, account)

        assert result == {"error": code}
        db.refresh(account)
        assert account.sync_last_error == message
        assert account.sync_outcome != "sign_in_failed"
        assert classify_error(account.sync_last_error) == SYNC_FAILED
        assert account.sync_started_at is None

    def test_the_daily_sync_still_considers_the_account(self, db, monkeypatch):
        from services import psn, scheduled_syncs, sync_messages

        user = make_user(db)
        account = _account(db, user)
        account.sync_last_error = sync_messages.PSN_BUDGET_STOPPED
        db.commit()
        monkeypatch.setattr("services.unlock_backfill.psn_has_headroom", lambda: True)

        assert scheduled_syncs._skip_reason(account, datetime.now(timezone.utc)) is None


class TestUnexpectedFailure:
    def test_a_generic_failure_is_recorded_not_raised(self, db, monkeypatch):
        user = make_user(db)
        account = _account(db, user)

        def boom(token):
            raise RuntimeError("connection reset")

        monkeypatch.setattr("services.psn.fetch_library", boom)

        result = run_psn_sync(db, account)

        assert result == {"error": "sync_failed"}
        db.refresh(account)
        assert "connection reset" in account.sync_last_error
        assert account.sync_started_at is None  # cleared even on failure

    def test_sync_started_at_is_always_cleared_even_on_failure(self, db, monkeypatch):
        """A crash that left this set would wedge every future sync attempt —
        covered separately from the assertion above to make the intent explicit."""
        user = make_user(db)
        account = _account(db, user)
        monkeypatch.setattr("services.psn.fetch_library", lambda token: (_ for _ in ()).throw(RuntimeError()))

        run_psn_sync(db, account)

        db.refresh(account)
        assert account.sync_started_at is None


class TestStatsCache:
    """The Stats page caches its totals for a few minutes. A background sync
    changes playtime without anyone touching the library screen, so the sync
    itself must drop the cached totals, or Stats lags behind the live data."""

    def test_a_successful_sync_clears_the_cached_stats(self, db, monkeypatch):
        user = make_user(db)
        account = _account(db, user)
        cleared = []
        monkeypatch.setattr("services.psn.fetch_library", lambda token: {"titles": []})
        monkeypatch.setattr("services.psn_sync.import_library", lambda db_, user_, titles: {"imported": 0})
        monkeypatch.setattr("api.stats._invalidate", lambda user_id: cleared.append(user_id))

        run_psn_sync(db, account)

        assert cleared == [user.id]

    def test_a_failed_sync_still_clears_the_cached_stats(self, db, monkeypatch):
        user = make_user(db)
        account = _account(db, user)
        cleared = []

        def boom(token):
            raise RuntimeError("PSN unreachable")

        monkeypatch.setattr("services.psn.fetch_library", boom)
        monkeypatch.setattr("api.stats._invalidate", lambda user_id: cleared.append(user_id))

        run_psn_sync(db, account)

        # A sync can fail after part of the library was already saved.
        assert cleared == [user.id]

    def test_the_cache_is_cleared_even_when_the_final_save_fails(self, db, monkeypatch):
        """The clear must not depend on the closing commit succeeding."""
        user = make_user(db)
        account = _account(db, user)
        cleared = []
        monkeypatch.setattr("services.psn.fetch_library", lambda token: {"titles": []})
        monkeypatch.setattr("services.psn_sync.import_library", lambda db_, user_, titles: {"imported": 0})
        monkeypatch.setattr("api.stats._invalidate", lambda user_id: cleared.append(user_id))

        class FailingCommit:
            """Wraps the real session; the commit after the sync raises."""
            def __init__(self, real):
                self._real, self._calls = real, 0
            def commit(self):
                self._calls += 1
                if self._calls > 1:  # the first commit marks the sync as started
                    raise RuntimeError("database went away")
                self._real.commit()
            def __getattr__(self, name):
                return getattr(self._real, name)

        with pytest.raises(RuntimeError):
            run_psn_sync(FailingCommit(db), account)

        assert cleared == [user.id]


def test_a_clean_sync_ends_the_rest_steps_and_a_stopped_one_does_not(db, monkeypatch):
    from services import psn

    finished = []
    monkeypatch.setattr("services.call_guard.finish_sync", lambda url, service, ok: finished.append((service, ok)))
    monkeypatch.setattr("tasks.sync_tasks.record_playtime_snapshot", lambda *a, **k: None)
    monkeypatch.setattr("tasks.sync_tasks.kick_details_enrichment", lambda *a, **k: None)
    monkeypatch.setattr("services.psn_sync.import_library", lambda db_, user_, titles: {"imported": 0})
    user = make_user(db)
    account = _account(db, user)

    monkeypatch.setattr("services.psn.fetch_library", lambda token: {"titles": []})
    run_psn_sync(db, account)
    assert finished == [("psn", True)]

    def stopped(token):
        raise psn.PSNThrottled("slow")

    monkeypatch.setattr("services.psn.fetch_library", stopped)
    run_psn_sync(db, account)
    assert finished == [("psn", True)]
