"""Migration 0068 must be additive and reversible. The round trip runs the real
upgrade and downgrade against a throwaway database."""
import importlib.util
from pathlib import Path

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

PATH = Path(__file__).resolve().parents[2] / "alembic" / "versions" / "0068_recommendation_calibration.py"


def _load():
    spec = importlib.util.spec_from_file_location("m0068", PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _engine_with_prior_schema():
    engine = sa.create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        conn.execute(sa.text("CREATE TABLE users (id INTEGER PRIMARY KEY)"))
        conn.execute(sa.text("CREATE TABLE recommendation_delivered (id INTEGER PRIMARY KEY, game_id INTEGER)"))
        conn.execute(sa.text("INSERT INTO users (id) VALUES (1)"))
        conn.execute(sa.text("INSERT INTO recommendation_delivered (id, game_id) VALUES (1, 7)"))
    return engine


def _run(engine, module, direction):
    with engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)):
            # the module imported `op` at load time; point it at this context
            module.op = __import__("alembic").op
            getattr(module, direction)()


def test_chain():
    module = _load()
    assert module.revision == "0068" and module.down_revision == "0067"


def test_round_trip_keeps_existing_rows_and_removes_what_it_added():
    module = _load()
    engine = _engine_with_prior_schema()

    _run(engine, module, "upgrade")
    inspector = sa.inspect(engine)
    assert "model_performance" in inspector.get_table_names()
    columns = {c["name"]: c for c in inspector.get_columns("recommendation_delivered")}
    assert columns["strength_score"]["nullable"] is True
    with engine.connect() as conn:
        row = conn.execute(sa.text("SELECT game_id, strength_score FROM recommendation_delivered")).one()
    assert row == (7, None)  # existing rows are kept and have no stored score

    _run(engine, module, "downgrade")
    inspector = sa.inspect(engine)
    assert "model_performance" not in inspector.get_table_names()
    assert "strength_score" not in {c["name"] for c in inspector.get_columns("recommendation_delivered")}
    with engine.connect() as conn:
        assert conn.execute(sa.text("SELECT game_id FROM recommendation_delivered")).scalar() == 7
