"""Migration 0073 adds the Switch play day table and nothing else, and is
reversible (specs/playtime-snapshots.md, Phase 3)."""
import importlib.util
from pathlib import Path

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

PATH = Path(__file__).resolve().parents[2] / "alembic" / "versions" / "0073_switch_play_days.py"


def _load():
    spec = importlib.util.spec_from_file_location("m0073", PATH)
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
        conn.execute(sa.text("CREATE TABLE users (id INTEGER PRIMARY KEY)"))
        conn.execute(sa.text("CREATE TABLE games (id INTEGER PRIMARY KEY)"))
        conn.execute(sa.text("CREATE TABLE playtime_snapshots (id INTEGER PRIMARY KEY)"))
        conn.execute(sa.text("INSERT INTO users (id) VALUES (1)"))
        conn.execute(sa.text("INSERT INTO playtime_snapshots (id) VALUES (1)"))
    return engine


def test_chain_follows_0072():
    module = _load()
    assert module.revision == "0073" and module.down_revision == "0072"


def test_upgrade_creates_only_the_new_table():
    module = _load()
    engine = _engine()
    _run(engine, module, "upgrade")

    inspector = sa.inspect(engine)
    columns = {c["name"]: c for c in inspector.get_columns("switch_play_days")}
    assert set(columns) == {"id", "user_id", "game_id", "play_date", "recorded_at"}
    assert columns["play_date"]["nullable"] is False
    uniques = [tuple(u["column_names"]) for u in inspector.get_unique_constraints("switch_play_days")]
    assert ("user_id", "game_id", "play_date") in uniques
    with engine.begin() as conn:
        assert conn.execute(sa.text("SELECT COUNT(*) FROM playtime_snapshots")).scalar() == 1


def test_downgrade_removes_only_the_new_table_and_can_rerun():
    module = _load()
    engine = _engine()
    for direction in ("upgrade", "downgrade"):
        _run(engine, module, direction)
    tables = set(sa.inspect(engine).get_table_names())
    assert "switch_play_days" not in tables
    assert {"users", "games", "playtime_snapshots"} <= tables
    _run(engine, module, "upgrade")
    assert "switch_play_days" in sa.inspect(engine).get_table_names()
