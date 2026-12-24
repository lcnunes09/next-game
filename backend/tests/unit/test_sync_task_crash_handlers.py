"""
The crash handlers of the manual platform sync tasks.

Each task wrapper has a last-resort `except` that records a failure on the
account when something blows up before the platform sync can report its own
error. That handler runs rarely, so a mistake in it (such as a missing import)
only shows up at the worst moment: the failure is then lost and the account is
left looking like a sync is still running.

The `@celery_app.task` decorator is a MagicMock under the test stub, which
turns the wrappers into mocks. The fixture below reloads the module with a
pass-through decorator so the real wrapper functions can be called directly.
"""
import importlib

import pytest

import platforms
from models import PlatformAccount
from tests.conftest import make_user


@pytest.fixture
def real_tasks():
    from tasks.celery_app import celery_app
    import tasks.sync_tasks as sync_tasks

    def passthrough(*_args, **_kwargs):
        return lambda fn: fn

    original = celery_app.task
    celery_app.task = passthrough
    importlib.reload(sync_tasks)
    yield sync_tasks
    celery_app.task = original
    importlib.reload(sync_tasks)


class _SessionThatStaysOpen:
    """Wraps the test session so the task's `db.close()` does not detach the
    account the test still needs to read afterwards."""

    def __init__(self, session):
        self._session = session

    def __getattr__(self, name):
        return getattr(self._session, name)

    def close(self):
        pass


def _account(db, platform):
    user = make_user(db)
    account = PlatformAccount(
        user_id=user.id, platform=platform,
        platform_user_id="id-1", oauth_token="fake-token",
    )
    db.add(account)
    db.commit()
    db.refresh(account)
    return account


CASES = [
    ("sync_psn_library_task", "run_psn_sync", platforms.PLAYSTATION, "PSN sync failed unexpectedly"),
    ("sync_switch_library_task", "run_switch_sync", platforms.SWITCH, "Switch sync failed unexpectedly"),
]


@pytest.mark.parametrize("task_name, runner_name, platform, message", CASES)
def test_a_crash_before_the_sync_reports_is_recorded_not_raised(
    db, monkeypatch, real_tasks, task_name, runner_name, platform, message
):
    account = _account(db, platform)
    monkeypatch.setattr(real_tasks, runner_name, lambda db_, acct: (_ for _ in ()).throw(RuntimeError("boom")))
    monkeypatch.setattr("database.SessionLocal", lambda: _SessionThatStaysOpen(db))

    result = getattr(real_tasks, task_name)(None, user_id=account.user_id)

    db.refresh(account)
    assert result == {"error": "unexpected"}
    assert message in account.sync_last_error
    assert account.sync_started_at is None
