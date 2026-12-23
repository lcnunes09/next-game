"""
Unit tests for services/embedder_worker.py and services/embedder_service.py
(specs/model-lifecycle.md, Phase 3).

The service keeps the embedding model in a child process that exists only
while someone is using it. These tests run the real service code against a
real child process that executes the real worker protocol, with a small
deterministic stand-in for the model, so no PyTorch or model files are needed.
"""
import base64
import io
import json
import sys
import textwrap
import time

import numpy as np
import pytest
from fastapi.testclient import TestClient

from services import embedder_service as svc
from services import embedder_worker as worker

TOKEN = "test-embedder-token-for-the-suite-32chars!!"
DIM = 8

# The child process: the real worker loop around a hash-based stand-in model.
# A marker line on stderr lets tests see how many times a model "loaded".
FAKE_CHILD = textwrap.dedent(
    f"""
    import hashlib, sys
    import numpy as np
    from services.embedder_worker import serve

    def embed(texts):
        rows = []
        for t in texts:
            seed = int.from_bytes(hashlib.sha256(t.encode()).digest()[:4], "little")
            v = np.random.default_rng(seed).random({DIM}).astype(np.float32)
            rows.append(v / np.linalg.norm(v))
        return np.vstack(rows) if rows else np.zeros((0, {DIM}), dtype=np.float32)

    sys.exit(serve(sys.stdin, sys.stdout, embed=embed))
    """
)

CRASH_ON_LOAD = "import sys; print('{\"error\": \"model files are missing\"}', flush=True); sys.exit(1)"
EXIT_SILENTLY = "import sys; sys.exit(3)"


def _decode(payload: dict) -> np.ndarray:
    raw = base64.b64decode(payload["vectors"])
    return np.frombuffer(raw, dtype=np.float32).reshape(payload["count"], payload["dim"])


@pytest.fixture
def manager():
    created = []

    def make(code: str = FAKE_CHILD, **kwargs) -> svc.EmbedderProcess:
        proc = svc.EmbedderProcess(
            command=[sys.executable, "-c", code], idle_seconds=kwargs.pop("idle_seconds", 600), **kwargs
        )
        created.append(proc)
        return proc

    yield make
    for proc in created:
        proc.stop()


class TestWorkerProtocol:
    def _run(self, lines, embed):
        stdin = io.StringIO("".join(json.dumps(line) + "\n" for line in lines))
        stdout = io.StringIO()
        code = worker.serve(stdin, stdout, embed=embed)
        replies = [json.loads(line) for line in stdout.getvalue().splitlines()]
        return code, replies

    def test_announces_ready_then_answers_each_request(self):
        embed = lambda texts: np.ones((len(texts), 4), dtype=np.float32)
        code, replies = self._run([{"texts": ["a", "b"]}, {"texts": ["c"]}], embed)
        assert code == 0
        assert replies[0] == {"ready": True}
        assert _decode(replies[1]).shape == (2, 4)
        assert _decode(replies[2]).shape == (1, 4)

    def test_vectors_survive_the_wire_exactly(self):
        original = np.random.default_rng(1).random((3, 384)).astype(np.float32)
        _, replies = self._run([{"texts": ["x", "y", "z"]}], lambda texts: original)
        np.testing.assert_array_equal(_decode(replies[1]), original)

    def test_a_failing_request_reports_an_error_and_keeps_serving(self):
        calls = {"n": 0}

        def embed(texts):
            calls["n"] += 1
            if calls["n"] == 1:
                raise ValueError("boom")
            return np.ones((len(texts), 4), dtype=np.float32)

        _, replies = self._run([{"texts": ["a"]}, {"texts": ["b"]}], embed)
        assert "boom" in replies[1]["error"]
        assert _decode(replies[2]).shape == (1, 4)

    def test_a_malformed_line_is_an_error_not_a_crash(self):
        stdin = io.StringIO("not json\n")
        stdout = io.StringIO()
        assert worker.serve(stdin, stdout, embed=lambda t: np.zeros((0, 4), dtype=np.float32)) == 0
        assert "error" in json.loads(stdout.getvalue().splitlines()[1])

    def test_stops_cleanly_when_the_input_closes(self):
        code, replies = self._run([], lambda t: np.zeros((0, 4), dtype=np.float32))
        assert code == 0
        assert replies == [{"ready": True}]


class TestEmbedderProcess:
    def test_no_child_exists_until_the_first_request(self, manager):
        proc = manager()
        assert proc.is_running() is False

    def test_first_request_starts_the_child_and_returns_vectors(self, manager):
        proc = manager()
        payload = proc.embed(["action rpg"])
        assert proc.is_running() is True
        assert _decode(payload).shape == (1, DIM)

    def test_the_same_child_serves_later_requests(self, manager):
        proc = manager()
        proc.embed(["a"])
        pid = proc.pid
        proc.embed(["b"])
        assert proc.pid == pid

    def test_same_text_gives_the_same_vector(self, manager):
        proc = manager()
        first = _decode(proc.embed(["dark fantasy"]))
        second = _decode(proc.embed(["dark fantasy"]))
        np.testing.assert_array_equal(first, second)

    def test_idle_child_is_stopped_and_its_process_is_gone(self, manager):
        clock = {"t": 1000.0}
        proc = manager(idle_seconds=300, clock=lambda: clock["t"])
        proc.embed(["a"])
        pid = proc.pid
        clock["t"] += 299
        assert proc.reap() is False
        assert proc.is_running() is True
        clock["t"] += 2
        assert proc.reap() is True
        assert proc.is_running() is False
        assert proc.pid is None
        assert not _pid_alive(pid)

    def test_a_request_after_idle_unload_starts_a_fresh_child_and_succeeds(self, manager):
        clock = {"t": 0.0}
        proc = manager(idle_seconds=60, clock=lambda: clock["t"])
        before = _decode(proc.embed(["same text"]))
        old_pid = proc.pid
        clock["t"] += 120
        proc.reap()
        after = _decode(proc.embed(["same text"]))
        assert proc.pid not in (None, old_pid)
        np.testing.assert_array_equal(before, after)

    def test_use_keeps_the_child_alive(self, manager):
        clock = {"t": 0.0}
        proc = manager(idle_seconds=100, clock=lambda: clock["t"])
        proc.embed(["a"])
        clock["t"] += 80
        proc.embed(["b"])
        clock["t"] += 80
        assert proc.reap() is False

    def test_reap_does_nothing_when_no_child_runs(self, manager):
        assert manager().reap() is False

    def test_a_crashed_child_is_replaced_on_the_next_request(self, manager):
        proc = manager()
        proc.embed(["a"])
        proc._child.kill()
        proc._child.wait()
        assert _decode(proc.embed(["b"])).shape == (1, DIM)

    def test_load_failure_surfaces_the_workers_message(self, manager):
        proc = manager(CRASH_ON_LOAD)
        with pytest.raises(svc.EmbedderUnavailable, match="model files are missing"):
            proc.embed(["a"])
        assert proc.is_running() is False

    def test_a_child_that_exits_without_a_message_is_reported(self, manager):
        proc = manager(EXIT_SILENTLY)
        with pytest.raises(svc.EmbedderUnavailable, match="exited"):
            proc.embed(["a"])

    def test_a_child_that_never_becomes_ready_is_stopped(self, manager):
        proc = manager("import time; time.sleep(60)", ready_timeout=0.5)
        started = time.monotonic()
        with pytest.raises(svc.EmbedderUnavailable, match="did not become ready"):
            proc.embed(["a"])
        assert time.monotonic() - started < 10
        assert proc.is_running() is False

    def test_stop_ends_the_child(self, manager):
        proc = manager()
        proc.embed(["a"])
        pid = proc.pid
        proc.stop()
        assert not _pid_alive(pid)


def _pid_alive(pid: int) -> bool:
    try:
        import os

        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    # A zombie still answers signal 0; the manager waits on its child, so a
    # pid that answers here after stop() would be a leak.
    try:
        with open(f"/proc/{pid}/stat") as fh:
            return fh.read().split(") ")[-1].split()[0] != "Z"
    except FileNotFoundError:
        return False


@pytest.fixture
def app_client(monkeypatch):
    monkeypatch.setenv("API_SECRET_KEY", TOKEN)
    proc = svc.EmbedderProcess(command=[sys.executable, "-c", FAKE_CHILD], idle_seconds=600)
    app = svc.create_app(proc)
    with TestClient(app) as client:
        client.proc = proc
        yield client
    proc.stop()


AUTH = {"Authorization": f"Bearer {TOKEN}"}


class TestHttpApi:
    def test_health_is_ok_and_never_starts_the_model(self, app_client):
        resp = app_client.get("/health")
        assert resp.status_code == 200
        assert resp.json() == {"status": "ok", "model": "idle"}
        assert app_client.proc.is_running() is False

    def test_health_reports_a_loaded_model_after_use(self, app_client):
        app_client.post("/embed", json={"texts": ["a"]}, headers=AUTH)
        assert app_client.get("/health").json()["model"] == "loaded"

    def test_embed_returns_vectors(self, app_client):
        resp = app_client.post("/embed", json={"texts": ["a", "b"]}, headers=AUTH)
        assert resp.status_code == 200
        body = resp.json()
        assert (body["count"], body["dim"]) == (2, DIM)
        assert _decode(body).dtype == np.float32

    def test_embed_requires_the_shared_key(self, app_client):
        assert app_client.post("/embed", json={"texts": ["a"]}).status_code == 401
        bad = {"Authorization": "Bearer wrong"}
        assert app_client.post("/embed", json={"texts": ["a"]}, headers=bad).status_code == 401
        assert app_client.proc.is_running() is False

    def test_embed_rejects_oversized_batches(self, app_client):
        too_many = {"texts": ["x"] * (svc.MAX_TEXTS + 1)}
        assert app_client.post("/embed", json=too_many, headers=AUTH).status_code == 422

    def test_embed_rejects_non_text(self, app_client):
        assert app_client.post("/embed", json={"texts": [1, 2]}, headers=AUTH).status_code == 422

    def test_load_failure_is_a_503_with_the_reason(self, monkeypatch):
        monkeypatch.setenv("API_SECRET_KEY", TOKEN)
        proc = svc.EmbedderProcess(command=[sys.executable, "-c", CRASH_ON_LOAD], idle_seconds=60)
        with TestClient(svc.create_app(proc)) as client:
            resp = client.post("/embed", json={"texts": ["a"]}, headers=AUTH)
            assert resp.status_code == 503
            assert "model files are missing" in resp.json()["detail"]
            assert client.get("/health").status_code == 200

    def test_startup_fails_loudly_without_a_shared_key(self, monkeypatch):
        monkeypatch.delenv("API_SECRET_KEY", raising=False)
        with pytest.raises(RuntimeError, match="API_SECRET_KEY"):
            with TestClient(svc.create_app(svc.EmbedderProcess(command=["true"]))):
                pass


class TestServiceStaysLight:
    def test_importing_the_service_does_not_import_the_ml_stack(self):
        import subprocess

        code = (
            "import sys; import services.embedder_service; "
            "bad = [m for m in ('torch', 'sentence_transformers', 'transformers') if m in sys.modules]; "
            "sys.exit(1 if bad else 0)"
        )
        result = subprocess.run([sys.executable, "-c", code], cwd=_backend_dir(), capture_output=True)
        assert result.returncode == 0, result.stderr.decode()


def _backend_dir() -> str:
    import pathlib

    return str(pathlib.Path(__file__).resolve().parents[3])
