"""Migration 0080 adds platform_fetch_log and its downgrade removes only that table."""
import importlib.util
from pathlib import Path

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

PATH = Path(__file__).resolve().parents[2] / "alembic" / "versions" / "0080_platform_fetch_log.py"


def _load():
    spec = importlib.util.spec_from_file_location("m0080", PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run(engine, module, direction):
    with engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)):
            getattr(module, direction)()


def test_upgrade_creates_the_table_and_downgrade_drops_only_it():
    engine = sa.create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        conn.execute(sa.text("CREATE TABLE users (id INTEGER PRIMARY KEY)"))
    module = _load()

    _run(engine, module, "upgrade")
    columns = {c["name"] for c in sa.inspect(engine).get_columns("platform_fetch_log")}
    assert columns == {"id", "user_id", "service", "item_key", "fetched_at"}

    _run(engine, module, "downgrade")
    names = set(sa.inspect(engine).get_table_names())
    assert "platform_fetch_log" not in names and "users" in names


def test_one_row_per_user_service_and_item():
    engine = sa.create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        conn.execute(sa.text("CREATE TABLE users (id INTEGER PRIMARY KEY)"))
    _run(engine, _load(), "upgrade")
    insert = sa.text("INSERT INTO platform_fetch_log (user_id, service, item_key, fetched_at) VALUES (1, 'xbox', 'a', '2026-12-26')")
    with engine.begin() as conn:
        conn.execute(insert)
    try:
        with engine.begin() as conn:
            conn.execute(insert)
        raised = False
    except sa.exc.IntegrityError:
        raised = True
    assert raised
