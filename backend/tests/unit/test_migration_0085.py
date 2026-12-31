"""Migration 0085 adds orthogonal trophy hunt columns to user_games."""
import importlib.util
from pathlib import Path

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

PATH = Path(__file__).resolve().parents[2] / "alembic" / "versions" / "0085_trophy_hunt.py"


def _load():
    spec = importlib.util.spec_from_file_location("m0085", PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run(engine, module, direction):
    with engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)):
            getattr(module, direction)()


def _engine_at_0084():
    engine = sa.create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        conn.execute(
            sa.text(
                """
                CREATE TABLE user_games (
                    id INTEGER PRIMARY KEY,
                    user_id INTEGER NOT NULL,
                    game_id INTEGER NOT NULL,
                    status VARCHAR(20) DEFAULT 'backlog',
                    is_favorite BOOLEAN DEFAULT 0
                )
                """
            )
        )
        conn.execute(
            sa.text(
                "INSERT INTO user_games (id, user_id, game_id, status, is_favorite) VALUES (1, 1, 10, 'played', 1)"
            )
        )
    return engine


def test_revision_chains_from_0084():
    module = _load()
    assert module.revision == "0085"
    assert module.down_revision == "0084"


def test_upgrade_adds_trophy_hunt_columns_with_defaults():
    engine = _engine_at_0084()
    _run(engine, _load(), "upgrade")

    inspector = sa.inspect(engine)
    cols = {c["name"]: c for c in inspector.get_columns("user_games")}
    assert "trophy_hunting" in cols
    assert cols["trophy_hunting"]["nullable"] is False
    assert "trophy_hunt_goal" in cols
    assert cols["trophy_hunt_goal"]["nullable"] is True

    with engine.connect() as conn:
        row = conn.execute(
            sa.text("SELECT id, status, is_favorite, trophy_hunting, trophy_hunt_goal FROM user_games WHERE id = 1")
        ).fetchone()
    assert row is not None
    assert row.status == "played"
    assert bool(row.is_favorite) is True
    assert bool(row.trophy_hunting) is False
    assert row.trophy_hunt_goal is None


def test_downgrade_removes_trophy_hunt_columns():
    engine = _engine_at_0084()
    module = _load()
    _run(engine, module, "upgrade")
    _run(engine, module, "downgrade")

    inspector = sa.inspect(engine)
    cols = {c["name"] for c in inspector.get_columns("user_games")}
    assert "trophy_hunting" not in cols
    assert "trophy_hunt_goal" not in cols
    assert "status" in cols
    assert "is_favorite" in cols
