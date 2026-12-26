"""Migration 0079 clears reviews_exhausted_at only for games with no saved reviews."""
import importlib.util
from pathlib import Path

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

PATH = Path(__file__).resolve().parents[2] / "alembic" / "versions" / "0079_reset_wrongly_exhausted_reviews.py"


def _load():
    spec = importlib.util.spec_from_file_location("m0079", PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _engine():
    engine = sa.create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        conn.execute(sa.text("CREATE TABLE games (id INTEGER PRIMARY KEY, steam_appid INTEGER, reviews_exhausted_at TIMESTAMP)"))
        conn.execute(sa.text("CREATE TABLE game_reviews (id INTEGER PRIMARY KEY, steam_appid INTEGER)"))
        conn.execute(sa.text("INSERT INTO games VALUES (1, 10, '2026-11-01'), (2, 20, '2026-11-01'), (3, 30, NULL)"))
        conn.execute(sa.text("INSERT INTO game_reviews VALUES (1, 20)"))
    return engine


def _run(engine, module, direction):
    with engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)):
            module.op = __import__("alembic").op
            getattr(module, direction)()


def _marks(engine):
    with engine.begin() as conn:
        return dict(conn.execute(sa.text("SELECT id, reviews_exhausted_at IS NOT NULL FROM games")).all())


def test_chain_follows_0078():
    module = _load()
    assert module.revision == "0079" and module.down_revision == "0078"


def test_clears_marks_only_where_no_reviews_are_saved_and_deletes_nothing():
    module = _load()
    engine = _engine()
    _run(engine, module, "upgrade")
    # game 1: no reviews -> cleared; game 2 has reviews -> kept; game 3 never marked
    assert _marks(engine) == {1: 0, 2: 1, 3: 0}
    with engine.begin() as conn:
        assert conn.execute(sa.text("SELECT COUNT(*) FROM games")).scalar() == 3
        assert conn.execute(sa.text("SELECT COUNT(*) FROM game_reviews")).scalar() == 1


def test_downgrade_is_a_harmless_no_op():
    module = _load()
    engine = _engine()
    _run(engine, module, "downgrade")
    assert _marks(engine) == {1: 1, 2: 1, 3: 0}
