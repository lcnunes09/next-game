"""Migration 0077 adds the play-change log tables and nothing else, and is
reversible (specs/year-wrap-up-truthful-data.md)."""
import importlib.util
from pathlib import Path

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

PATH = Path(__file__).resolve().parents[2] / "alembic" / "versions" / "0077_play_changes.py"


def _load():
    spec = importlib.util.spec_from_file_location("m0077", PATH)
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
        for table in ("users", "games", "playtime_snapshots"):
            conn.execute(sa.text(f"CREATE TABLE {table} (id INTEGER PRIMARY KEY)"))
        conn.execute(sa.text("INSERT INTO playtime_snapshots (id) VALUES (1)"))
    return engine


def test_chain_follows_0076():
    module = _load()
    assert module.revision == "0077" and module.down_revision == "0076"


def test_upgrade_creates_only_the_two_new_tables():
    module = _load()
    engine = _engine()
    _run(engine, module, "upgrade")
    inspector = sa.inspect(engine)
    changes = {c["name"]: c for c in inspector.get_columns("play_changes")}
    assert set(changes) == {"id", "user_id", "game_id", "platform", "observed_on", "minutes_gained",
                            "window_start", "days_since_check", "recorded_at"}
    assert all(changes[c]["nullable"] is False for c in ("minutes_gained", "window_start", "days_since_check"))
    baselines = {c["name"] for c in inspector.get_columns("play_baselines")}
    assert baselines == {"id", "user_id", "game_id", "platform", "minutes", "checked_at"}
    uniques = [tuple(u["column_names"]) for u in inspector.get_unique_constraints("play_baselines")]
    assert ("user_id", "game_id", "platform") in uniques
    with engine.begin() as conn:
        assert conn.execute(sa.text("SELECT COUNT(*) FROM playtime_snapshots")).scalar() == 1


def test_downgrade_removes_only_the_new_tables_and_can_rerun():
    module = _load()
    engine = _engine()
    for direction in ("upgrade", "downgrade"):
        _run(engine, module, direction)
    tables = set(sa.inspect(engine).get_table_names())
    assert not ({"play_changes", "play_baselines"} & tables)
    assert {"users", "games", "playtime_snapshots"} <= tables
    _run(engine, module, "upgrade")
    assert {"play_changes", "play_baselines"} <= set(sa.inspect(engine).get_table_names())
