"""
The Nintendo Switch sync task's actual logic — `run_switch_sync`, not the
Celery-decorated wrapper around it, which becomes unreachable under the test
stub the same way sync_psn_library_task's own wrapper is (see
test_psn_sync_task.py, the direct precedent for this file's shape).

The one behaviour worth stating plainly: this task is never in
celery_app.py's beat_schedule, and nothing here should assume it runs on any
schedule at all — every path is exercised by calling it directly, exactly the
way a manual "sync now" trigger would.
"""
from datetime import datetime, timedelta, timezone

import platforms
from models import PlatformAccount
from tasks.sync_tasks import run_switch_sync
from tests.conftest import make_user


def _account(db, user, **kwargs):
    defaults = dict(
        user_id=user.id, platform=platforms.SWITCH,
        platform_user_id="na-account-id", oauth_token="fake-session-token",
    )
    defaults.update(kwargs)
    account = PlatformAccount(**defaults)
    db.add(account)
    db.commit()
    db.refresh(account)
    return account


class TestSkipConditions:
    def test_no_account_is_skipped_not_an_error(self, db):
        assert run_switch_sync(db, None) == {"skipped": "no_switch_account_linked"}

    def test_an_account_with_no_token_is_skipped(self, db):
        user = make_user(db)
        account = _account(db, user, oauth_token=None)

        assert run_switch_sync(db, account) == {"skipped": "switch_account_has_no_token"}

    def test_a_sync_already_in_progress_is_skipped(self, db):
        user = make_user(db)
        account = _account(db, user, sync_started_at=datetime.now(timezone.utc))

        assert run_switch_sync(db, account) == {"skipped": "sync_already_in_progress"}

    def test_a_stale_in_progress_flag_does_not_block_a_new_sync(self, db, monkeypatch):
        """A sync that crashed without clearing sync_started_at must not wedge
        every future sync forever."""
        user = make_user(db)
        stale = datetime.now(timezone.utc) - timedelta(hours=3)
        account = _account(db, user, sync_started_at=stale)

        monkeypatch.setattr(
            "services.nintendo.fetch_library",
            lambda token, na_id: {"titles": [], "device_count": 1},
        )
        monkeypatch.setattr("services.nintendo_sync.import_library", lambda db_, user_, titles: {"imported": 0})

        result = run_switch_sync(db, account)

        assert "skipped" not in result


class TestDetailsEnrichment:
    def test_a_successful_sync_starts_game_details_loading(self, db, monkeypatch):
        user = make_user(db)
        account = _account(db, user)
        kicks = []
        monkeypatch.setattr("services.nintendo.fetch_library", lambda token, na_id: {"titles": [], "device_count": 1})
        monkeypatch.setattr("services.nintendo_sync.import_library", lambda db_, user_, titles: {"imported": 0})
        # Patched in the imported function's own globals: other tests reload tasks.sync_tasks.
        monkeypatch.setitem(run_switch_sync.__globals__, "kick_details_enrichment", lambda: kicks.append(1))

        run_switch_sync(db, account)

        assert kicks == [1]

    def test_no_paired_console_does_not(self, db, monkeypatch):
        user = make_user(db)
        account = _account(db, user)
        kicks = []
        monkeypatch.setattr("services.nintendo.fetch_library", lambda token, na_id: {"titles": [], "device_count": 0})
        # Patched in the imported function's own globals: other tests reload tasks.sync_tasks.
        monkeypatch.setitem(run_switch_sync.__globals__, "kick_details_enrichment", lambda: kicks.append(1))

        run_switch_sync(db, account)

        assert kicks == []


class TestSuccessfulSync:
    def test_imports_and_records_last_sync_at(self, db, monkeypatch):
        user = make_user(db)
        account = _account(db, user)

        monkeypatch.setattr(
            "services.nintendo.fetch_library",
            lambda token, na_id: {"titles": ["fake-title"], "device_count": 1},
        )
        monkeypatch.setattr(
            "services.nintendo_sync.import_library",
            lambda db_, user_, titles: {"imported": len(titles), "failed": 0},
        )

        result = run_switch_sync(db, account)

        assert result == {"imported": 1, "failed": 0}
        db.refresh(account)
        assert account.last_sync_at is not None
        assert account.sync_last_error is None
        assert account.sync_started_at is None  # cleared, not left set

    def test_the_stored_session_token_and_na_id_are_what_get_used(self, db, monkeypatch):
        user = make_user(db)
        account = _account(db, user, oauth_token="the-real-session-token", platform_user_id="the-real-na-id")
        seen = []

        monkeypatch.setattr(
            "services.nintendo.fetch_library",
            lambda token, na_id: seen.append((token, na_id)) or {"titles": [], "device_count": 1},
        )
        monkeypatch.setattr("services.nintendo_sync.import_library", lambda db_, user_, titles: {"imported": 0})

        run_switch_sync(db, account)

        assert seen == [("the-real-session-token", "the-real-na-id")]


class TestNoPairedDevice:
    def test_zero_devices_is_a_distinct_actionable_error_not_a_silent_empty_sync(self, db, monkeypatch):
        user = make_user(db)
        account = _account(db, user)

        monkeypatch.setattr(
            "services.nintendo.fetch_library",
            lambda token, na_id: {"titles": [], "device_count": 0},
        )

        result = run_switch_sync(db, account)

        assert result == {"error": "no_paired_device"}
        db.refresh(account)
        assert "paired" in account.sync_last_error.lower()
        assert account.sync_started_at is None


class TestAuthExpired:
    def test_an_expired_session_token_is_reported_distinctly(self, db, monkeypatch):
        from services.nintendo import NintendoAuthenticationError

        user = make_user(db)
        account = _account(db, user)

        def raise_expired(token, na_id):
            raise NintendoAuthenticationError("expired")

        monkeypatch.setattr("services.nintendo.fetch_library", raise_expired)

        result = run_switch_sync(db, account)

        assert result == {"error": "auth_expired"}
        db.refresh(account)
        assert account.sync_last_error == "expired"
        assert account.sync_started_at is None


class TestUnexpectedFailure:
    def test_a_generic_failure_is_recorded_not_raised(self, db, monkeypatch):
        user = make_user(db)
        account = _account(db, user)

        def boom(token, na_id):
            raise RuntimeError("connection reset")

        monkeypatch.setattr("services.nintendo.fetch_library", boom)

        result = run_switch_sync(db, account)

        assert result == {"error": "sync_failed"}
        db.refresh(account)
        assert "connection reset" in account.sync_last_error
        assert account.sync_started_at is None  # cleared even on failure


class TestStatsCache:
    """A background sync changes playtime, so it must drop the cached Stats
    totals; otherwise the Stats page lags behind the live library."""

    def test_a_successful_sync_clears_the_cached_stats(self, db, monkeypatch):
        user = make_user(db)
        account = _account(db, user)
        cleared = []
        monkeypatch.setattr(
            "services.nintendo.fetch_library",
            lambda token, user_id: {"device_count": 1, "titles": []},
        )
        monkeypatch.setattr("services.nintendo_sync.import_library", lambda db_, user_, titles: {"imported": 0})
        monkeypatch.setattr("api.stats._invalidate", lambda user_id: cleared.append(user_id))

        run_switch_sync(db, account)

        assert cleared == [user.id]

    def test_a_failed_sync_still_clears_the_cached_stats(self, db, monkeypatch):
        user = make_user(db)
        account = _account(db, user)
        cleared = []

        def boom(token, user_id):
            raise RuntimeError("Nintendo unreachable")

        monkeypatch.setattr("services.nintendo.fetch_library", boom)
        monkeypatch.setattr("api.stats._invalidate", lambda user_id: cleared.append(user_id))

        run_switch_sync(db, account)

        assert cleared == [user.id]


class TestRefusedByNintendo:
    def test_a_refusal_shows_the_plain_message_not_the_http_text(self, db, monkeypatch):
        from services import nintendo

        user = make_user(db)
        account = _account(db, user)

        def refuse(token, na_id):
            raise nintendo.NintendoRequestRejectedError(nintendo.SWITCH_REQUEST_REJECTED)

        monkeypatch.setattr("services.nintendo.fetch_library", refuse)

        result = run_switch_sync(db, account)

        assert result == {"error": "request_rejected"}
        assert account.sync_last_error == nintendo.SWITCH_REQUEST_REJECTED
        assert "400" not in account.sync_last_error
        assert "http" not in account.sync_last_error.lower()
