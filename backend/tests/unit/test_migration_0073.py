"""Migration 0073 adds the two unlock-date progress tables and nothing else,
and is reversible (specs/playtime-snapshots.md, Phase 4)."""
import importlib.util
from pathlib import Path

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

PATH = Path(__file__).resolve().parents[2] / "alembic" / "versions" / "0073_unlock_backfill.py"
NEW_TABLES = {"unlock_backfill_state", "unlock_backfill_marks"}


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


def _engine_with_parents():
    engine = sa.create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        conn.execute(sa.text("CREATE TABLE users (id INTEGER PRIMARY KEY)"))
        conn.execute(sa.text("CREATE TABLE user_game_sources (id INTEGER PRIMARY KEY)"))
        conn.execute(sa.text("INSERT INTO users (id) VALUES (1)"))
        conn.execute(sa.text("INSERT INTO user_game_sources (id) VALUES (7)"))
    return engine


def test_chain_follows_0072():
    module = _load()
    assert module.revision == "0073" and module.down_revision == "0072"


def test_upgrade_creates_both_tables_and_leaves_other_rows_alone():
    module = _load()
    engine = _engine_with_parents()
    _run(engine, module, "upgrade")

    inspector = sa.inspect(engine)
    assert NEW_TABLES <= set(inspector.get_table_names())
    state = {c["name"] for c in inspector.get_columns("unlock_backfill_state")}
    assert state == {"user_id", "status", "anytime", "started_at", "last_run_at", "last_note"}
    marks = {c["name"] for c in inspector.get_columns("unlock_backfill_marks")}
    assert marks == {"user_game_source_id", "outcome", "attempts", "checked_at"}
    with engine.begin() as conn:
        assert conn.execute(sa.text("SELECT COUNT(*) FROM users")).scalar() == 1
        assert conn.execute(sa.text("SELECT COUNT(*) FROM user_game_sources")).scalar() == 1


def test_downgrade_removes_only_the_new_tables():
    module = _load()
    engine = _engine_with_parents()
    _run(engine, module, "upgrade")
    _run(engine, module, "downgrade")

    tables = set(sa.inspect(engine).get_table_names())
    assert not (NEW_TABLES & tables)
    assert {"users", "user_game_sources"} <= tables


def test_upgrade_can_run_again_after_a_downgrade():
    module = _load()
    engine = _engine_with_parents()
    for direction in ("upgrade", "downgrade", "upgrade"):
        _run(engine, module, direction)
    assert NEW_TABLES <= set(sa.inspect(engine).get_table_names())
