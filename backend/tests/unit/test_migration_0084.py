"""Migration 0084 adds achievement hub columns to user_game_achievements and platform_accounts."""
import importlib.util
from pathlib import Path

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

PATH = Path(__file__).resolve().parents[2] / "alembic" / "versions" / "0084_achievements_hub_data.py"

NEW_ACHIEVEMENT_COLUMNS = {
    "rarity_pct",
    "points",
    "is_rare",
    "is_base_game",
    "set_id",
    "set_name",
    "icon_url",
}


def _load():
    spec = importlib.util.spec_from_file_location("m0084", PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run(engine, module, direction):
    with engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)):
            getattr(module, direction)()


def _engine_at_0083():
    engine = sa.create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        conn.execute(
            sa.text(
                """
                CREATE TABLE user_game_achievements (
                    id INTEGER PRIMARY KEY,
                    user_game_source_id INTEGER NOT NULL,
                    external_key VARCHAR(200) NOT NULL,
                    name VARCHAR(300),
                    description TEXT,
                    unlocked BOOLEAN NOT NULL DEFAULT 0,
                    unlocked_at DATETIME,
                    trophy_group_id VARCHAR(20),
                    trophy_type VARCHAR(20),
                    fetched_at DATETIME
                )
                """
            )
        )
        conn.execute(
            sa.text(
                """
                CREATE TABLE platform_accounts (
                    id INTEGER PRIMARY KEY,
                    user_id INTEGER NOT NULL,
                    platform VARCHAR(20) NOT NULL,
                    platform_user_id VARCHAR(64) NOT NULL
                )
                """
            )
        )
    return engine


def test_revision_chains_from_0083():
    module = _load()
    assert module.revision == "0084"
    assert module.down_revision == "0083"


def test_upgrade_adds_achievement_and_trophy_level_columns():
    engine = _engine_at_0083()
    _run(engine, _load(), "upgrade")

    inspector = sa.inspect(engine)
    ach_cols = {c["name"]: c for c in inspector.get_columns("user_game_achievements")}
    assert NEW_ACHIEVEMENT_COLUMNS.issubset(ach_cols.keys())
    for col in NEW_ACHIEVEMENT_COLUMNS:
        assert ach_cols[col]["nullable"] is True

    indexes = {i["name"] for i in inspector.get_indexes("user_game_achievements")}
    assert "ix_user_game_achievements_unlocked_at" in indexes

    acct_cols = {c["name"]: c for c in inspector.get_columns("platform_accounts")}
    assert "trophy_level" in acct_cols
    assert acct_cols["trophy_level"]["nullable"] is True


def test_downgrade_removes_added_columns_and_index():
    engine = _engine_at_0083()
    module = _load()
    _run(engine, module, "upgrade")
    _run(engine, module, "downgrade")

    inspector = sa.inspect(engine)
    ach_cols = {c["name"] for c in inspector.get_columns("user_game_achievements")}
    assert NEW_ACHIEVEMENT_COLUMNS.isdisjoint(ach_cols)

    indexes = {i["name"] for i in inspector.get_indexes("user_game_achievements")}
    assert "ix_user_game_achievements_unlocked_at" not in indexes

    acct_cols = {c["name"] for c in inspector.get_columns("platform_accounts")}
    assert "trophy_level" not in acct_cols
