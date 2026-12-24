"""Migration 0071 adds the thread link to chat pick records without touching
existing rows, and is reversible."""
import importlib.util
from pathlib import Path

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

PATH = Path(__file__).resolve().parents[2] / "alembic" / "versions" / "0071_chat_delivery_thread.py"


def _load():
    spec = importlib.util.spec_from_file_location("m0071", PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run(engine, module, direction):
    with engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)):
            module.op = __import__("alembic").op
            getattr(module, direction)()


def test_chain_and_round_trip_keep_existing_rows():
    module = _load()
    assert module.revision == "0071" and module.down_revision == "0070"
    engine = sa.create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        conn.execute(sa.text("CREATE TABLE recommendation_delivered (id INTEGER PRIMARY KEY, game_id INTEGER, context VARCHAR(32))"))
        conn.execute(sa.text("INSERT INTO recommendation_delivered (id, game_id, context) VALUES (1, 7, 'chat')"))
    _run(engine, module, "upgrade")
    columns = {c["name"]: c for c in sa.inspect(engine).get_columns("recommendation_delivered")}
    assert columns["chat_thread_id"]["nullable"] is True
    with engine.begin() as conn:
        assert conn.execute(sa.text("SELECT chat_thread_id FROM recommendation_delivered WHERE id = 1")).scalar() is None
    _run(engine, module, "downgrade")
    assert "chat_thread_id" not in {c["name"] for c in sa.inspect(engine).get_columns("recommendation_delivered")}
    with engine.begin() as conn:
        assert conn.execute(sa.text("SELECT COUNT(*) FROM recommendation_delivered")).scalar() == 1
