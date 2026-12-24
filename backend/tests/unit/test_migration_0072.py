"""Migration 0072 adds the playtime snapshot table and nothing else, and is
reversible (specs/playtime-snapshots.md)."""
import importlib.util
from pathlib import Path

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

PATH = Path(__file__).resolve().parents[2] / "alembic" / "versions" / "0072_playtime_snapshots.py"


def _load():
    spec = importlib.util.spec_from_file_location("m0072", PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run(engine, module, direction):
    with engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)):
            module.op = __import__("alembic").op
            getattr(module, direction)()


def _engine_with_parents():
    engine = sa.create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        conn.execute(sa.text("CREATE TABLE users (id INTEGER PRIMARY KEY)"))
        conn.execute(sa.text("CREATE TABLE games (id INTEGER PRIMARY KEY)"))
        conn.execute(sa.text("INSERT INTO users (id) VALUES (1)"))
        conn.execute(sa.text("INSERT INTO games (id) VALUES (7)"))
    return engine


def test_chain_follows_0071():
    module = _load()
    assert module.revision == "0072" and module.down_revision == "0071"


def test_upgrade_creates_the_table_and_leaves_other_rows_alone():
    module = _load()
    engine = _engine_with_parents()
    _run(engine, module, "upgrade")

    inspector = sa.inspect(engine)
    columns = {c["name"]: c for c in inspector.get_columns("playtime_snapshots")}
    assert set(columns) == {"id", "user_id", "game_id", "platform", "week_start", "playtime_minutes",
                            "playtime_2weeks", "last_played", "synced_at", "recorded_at"}
    assert columns["playtime_minutes"]["nullable"] is True
    assert columns["week_start"]["nullable"] is False
    uniques = [tuple(u["column_names"]) for u in inspector.get_unique_constraints("playtime_snapshots")]
    assert ("user_id", "game_id", "platform", "week_start") in uniques
    with engine.begin() as conn:
        assert conn.execute(sa.text("SELECT COUNT(*) FROM users")).scalar() == 1
        assert conn.execute(sa.text("SELECT COUNT(*) FROM games")).scalar() == 1


def test_downgrade_removes_only_the_new_table():
    module = _load()
    engine = _engine_with_parents()
    _run(engine, module, "upgrade")
    _run(engine, module, "downgrade")

    tables = set(sa.inspect(engine).get_table_names())
    assert "playtime_snapshots" not in tables
    assert {"users", "games"} <= tables
    with engine.begin() as conn:
        assert conn.execute(sa.text("SELECT COUNT(*) FROM users")).scalar() == 1


def test_upgrade_can_run_again_after_a_downgrade():
    module = _load()
    engine = _engine_with_parents()
    for direction in ("upgrade", "downgrade", "upgrade"):
        _run(engine, module, direction)
    assert "playtime_snapshots" in sa.inspect(engine).get_table_names()
