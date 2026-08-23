"""
Unit tests for the scheduled-sync target resolution.

The nightly beat job runs with no arguments, so it has to work out whose
library to sync. That answer comes from the signed-in account in the database —
there is no configured SteamID to fall back to, by design.
"""
from models import User
from tasks.sync_tasks import resolve_scheduled_steam_id


def test_returns_none_when_no_account_exists(db):
    assert resolve_scheduled_steam_id() is None


def test_returns_the_signed_in_account(db):
    db.add(User(steam_id="76561198010384944", display_name="Player"))
    db.commit()

    assert resolve_scheduled_steam_id() == "76561198010384944"


def test_returns_the_first_account_when_several_exist(db):
    """Single-user app; if extra rows ever appear, pick deterministically."""
    db.add(User(steam_id="76561198000000001", display_name="First"))
    db.add(User(steam_id="76561198000000002", display_name="Second"))
    db.commit()

    assert resolve_scheduled_steam_id() == "76561198000000001"


# Note: sync_library_task itself is not called here — conftest stubs Celery with
# a MagicMock, so the decorated task is not the real function. Its guard is a
# direct branch on resolve_scheduled_steam_id(), covered above.
