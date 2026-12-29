"""Migration 0082 adds platform_accounts.sync_outcome and gives existing rows the outcome their message meant."""
import importlib.util
from pathlib import Path

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

from services import sync_messages

PATH = Path(__file__).resolve().parents[2] / "alembic" / "versions" / "0082_platform_account_sync_outcome.py"


def _load():
    spec = importlib.util.spec_from_file_location("m0082", PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run(engine, module, direction):
    with engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)):
            getattr(module, direction)()


def _engine_with(rows):
    engine = sa.create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        conn.execute(sa.text("CREATE TABLE platform_accounts (id INTEGER PRIMARY KEY, sync_last_error TEXT)"))
        for i, message in enumerate(rows, start=1):
            conn.execute(sa.text("INSERT INTO platform_accounts (id, sync_last_error) VALUES (:i, :m)"), {"i": i, "m": message})
    return engine


def _outcomes(engine):
    with engine.begin() as conn:
        return [r[0] for r in conn.execute(sa.text("SELECT sync_outcome FROM platform_accounts ORDER BY id"))]


def test_a_rejected_sign_in_message_becomes_sign_in_failed():
    engine = _engine_with([sync_messages.PSN_CODE_REJECTED, sync_messages.TOKEN_UNREADABLE])
    _run(engine, _load(), "upgrade")
    assert _outcomes(engine) == ["sign_in_failed", "sign_in_failed"]


def test_a_stop_or_other_failure_becomes_error_never_sign_in_failed():
    engine = _engine_with([sync_messages.PSN_THROTTLED, "Xbox sync failed: boom"])
    _run(engine, _load(), "upgrade")
    assert _outcomes(engine) == ["error", "error"]


def test_a_row_with_no_message_stays_empty():
    engine = _engine_with([None])
    _run(engine, _load(), "upgrade")
    assert _outcomes(engine) == [None]


def test_downgrade_drops_only_the_column():
    engine = _engine_with(["x"])
    module = _load()
    _run(engine, module, "upgrade")
    _run(engine, module, "downgrade")
    assert {c["name"] for c in sa.inspect(engine).get_columns("platform_accounts")} == {"id", "sync_last_error"}


def test_the_messages_frozen_in_the_migration_are_the_ones_the_old_list_held():
    assert set(_load().SIGN_IN_FAILED_MESSAGES) == set(sync_messages.LEGACY_SIGN_IN_MESSAGES)
