"""Migration 0083 adds merge_history and users.merge_history_retention_days."""
import importlib.util
from pathlib import Path

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

PATH = Path(__file__).resolve().parents[2] / "alembic" / "versions" / "0083_merge_history.py"


def _load():
    spec = importlib.util.spec_from_file_location("m0083", PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run(engine, module, direction):
    with engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)):
            getattr(module, direction)()


def _engine_with_users():
    engine = sa.create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        conn.execute(sa.text("CREATE TABLE users (id INTEGER PRIMARY KEY, display_name TEXT)"))
        conn.execute(sa.text("INSERT INTO users (id, display_name) VALUES (1, 'Owner')"))
    return engine


def test_revision_chains_from_0082():
    module = _load()
    assert module.revision == "0083"
    assert module.down_revision == "0082"


def test_upgrade_adds_merge_history_table_and_retention_default():
    engine = _engine_with_users()
    _run(engine, _load(), "upgrade")

    inspector = sa.inspect(engine)
    assert "merge_history" in inspector.get_table_names()

    columns = {c["name"] for c in inspector.get_columns("merge_history")}
    assert columns == {
        "id",
        "user_id",
        "winner_game_id",
        "loser_game_id",
        "winner_name",
        "loser_name",
        "merge_source",
        "snapshot_json",
        "created_at",
        "undone_at",
    }

    indexes = {i["name"] for i in inspector.get_indexes("merge_history")}
    assert "ix_merge_history_user_id" in indexes
    assert "ix_merge_history_created_at" in indexes

    with engine.begin() as conn:
        retention = conn.execute(
            sa.text("SELECT merge_history_retention_days FROM users WHERE id = 1")
        ).scalar_one()
    assert retention == 90


def test_downgrade_removes_merge_history_and_retention_column():
    engine = _engine_with_users()
    module = _load()
    _run(engine, module, "upgrade")
    _run(engine, module, "downgrade")

    inspector = sa.inspect(engine)
    assert "merge_history" not in inspector.get_table_names()
    user_columns = {c["name"] for c in inspector.get_columns("users")}
    assert user_columns == {"id", "display_name"}
