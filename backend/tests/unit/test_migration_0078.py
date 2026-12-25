"""Migration 0078 adds users.time_zone and nothing else, and is reversible
(specs/year-wrap-up-truthful-data.md)."""
import importlib.util
from pathlib import Path

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

PATH = Path(__file__).resolve().parents[2] / "alembic" / "versions" / "0078_user_time_zone.py"


def _load():
    spec = importlib.util.spec_from_file_location("m0078", PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run(engine, module, direction):
    with engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)):
            module.op = __import__("alembic").op
            getattr(module, direction)()


def _engine():
    engine = sa.create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        conn.execute(sa.text("CREATE TABLE users (id INTEGER PRIMARY KEY, display_name VARCHAR(100))"))
        conn.execute(sa.text("INSERT INTO users (id, display_name) VALUES (1, 'Ana')"))
    return engine


def test_chain_follows_0077():
    module = _load()
    assert module.revision == "0078" and module.down_revision == "0077"


def test_upgrade_adds_a_utc_default_column_and_keeps_existing_rows():
    module = _load()
    engine = _engine()
    _run(engine, module, "upgrade")
    columns = {c["name"]: c for c in sa.inspect(engine).get_columns("users")}
    assert set(columns) == {"id", "display_name", "time_zone"}
    assert columns["time_zone"]["nullable"] is False
    with engine.begin() as conn:
        assert conn.execute(sa.text("SELECT display_name, time_zone FROM users")).one() == ("Ana", "UTC")


def test_downgrade_removes_only_the_column():
    module = _load()
    engine = _engine()
    _run(engine, module, "upgrade")
    _run(engine, module, "downgrade")
    assert {c["name"] for c in sa.inspect(engine).get_columns("users")} == {"id", "display_name"}
