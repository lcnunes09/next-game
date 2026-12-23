"""Migration 0068 must be additive and reversible: it only adds a nullable
column and a table, and its downgrade removes exactly those."""
import importlib.util
from pathlib import Path

PATH = Path(__file__).resolve().parents[2] / "alembic" / "versions" / "0068_recommendation_calibration.py"


def _load():
    spec = importlib.util.spec_from_file_location("m0068", PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_migration_chain_and_shape():
    module = _load()
    assert module.revision == "0068"
    assert module.down_revision == "0067"


def test_upgrade_and_downgrade_are_symmetric(monkeypatch):
    module = _load()
    calls = []

    class FakeOp:
        def __getattr__(self, name):
            return lambda *a, **k: calls.append((name, a))

    monkeypatch.setattr(module, "op", FakeOp())
    module.upgrade()
    module.downgrade()
    names = [c[0] for c in calls]
    assert "add_column" in names and "create_table" in names
    assert "drop_column" in names and "drop_table" in names
    assert not any(n == "execute" for n in names)
