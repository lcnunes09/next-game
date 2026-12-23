"""
Unit tests for the embedder-service client mode of services/embeddings.py
(specs/model-lifecycle.md, Phase 3).

With EMBEDDER_URL set, embed_text and embed_batch ask the embedder service
instead of loading PyTorch in this process. The model is never loaded here.
"""
import base64
import json
import os
import pathlib
import subprocess
import sys

import httpx
import numpy as np
import pytest

import services.embeddings as emb

URL = "http://embedder:8100"
TOKEN = "test-api-secret-key-for-nextgame-suite-32chars!!"


def _vectors(texts):
    """Deterministic stand-in vectors: one row per text."""
    return np.array([[len(t), 1.0, 0.5, -0.25] for t in texts], dtype=np.float32)


def _handler(seen=None):
    def handle(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        texts = json.loads(request.content)["texts"]
        vecs = _vectors(texts)
        return httpx.Response(
            200,
            json={
                "count": vecs.shape[0],
                "dim": vecs.shape[1],
                "vectors": base64.b64encode(vecs.tobytes()).decode(),
            },
        )

    return handle


@pytest.fixture
def remote(monkeypatch):
    monkeypatch.setenv("EMBEDDER_URL", URL)
    monkeypatch.setenv("API_SECRET_KEY", TOKEN)
    saved_client, saved_model = emb._remote_client, emb._embedder
    emb._remote_client = None
    emb._embedder = None

    def install(handler):
        emb._remote_client = httpx.Client(transport=httpx.MockTransport(handler))

    yield install
    emb._remote_client, emb._embedder = saved_client, saved_model


class TestMode:
    def test_local_when_no_url_is_set(self, monkeypatch):
        monkeypatch.delenv("EMBEDDER_URL", raising=False)
        assert emb.is_remote() is False

    def test_remote_when_a_url_is_set(self, monkeypatch):
        monkeypatch.setenv("EMBEDDER_URL", URL)
        assert emb.is_remote() is True

    def test_blank_url_means_local(self, monkeypatch):
        monkeypatch.setenv("EMBEDDER_URL", "  ")
        assert emb.is_remote() is False


class TestRemoteEmbedding:
    def test_embed_text_returns_one_float32_vector(self, remote):
        remote(_handler())
        vec = emb.embed_text("hello")
        assert vec.dtype == np.float32
        np.testing.assert_array_equal(vec, _vectors(["hello"])[0])

    def test_embed_batch_returns_one_row_per_text_in_order(self, remote):
        remote(_handler())
        out = emb.embed_batch(["a", "bb", "ccc"])
        np.testing.assert_array_equal(out, _vectors(["a", "bb", "ccc"]))

    def test_large_batches_are_split_and_reassembled_in_order(self, remote):
        seen = []
        remote(_handler(seen))
        texts = ["x" * (i % 7 + 1) for i in range(emb.REMOTE_CHUNK_SIZE * 2 + 5)]
        out = emb.embed_batch(texts)
        assert len(seen) == 3
        np.testing.assert_array_equal(out, _vectors(texts))

    def test_empty_batch_makes_no_request(self, remote):
        seen = []
        remote(_handler(seen))
        out = emb.embed_batch([])
        assert out.shape == (0, emb.EMBEDDING_DIM)
        assert seen == []

    def test_request_carries_the_shared_key_and_target(self, remote):
        seen = []
        remote(_handler(seen))
        emb.embed_text("hello")
        assert str(seen[0].url) == f"{URL}/embed"
        assert seen[0].headers["authorization"] == f"Bearer {TOKEN}"

    def test_trailing_slash_in_the_url_is_fine(self, remote, monkeypatch):
        monkeypatch.setenv("EMBEDDER_URL", URL + "/")
        seen = []
        remote(_handler(seen))
        emb.embed_text("hello")
        assert str(seen[0].url) == f"{URL}/embed"

    def test_this_process_never_holds_the_model(self, remote):
        remote(_handler())
        emb.embed_text("hello")
        assert emb.is_loaded() is False

    def test_results_match_local_embedding_of_the_same_model(self, remote):
        """Remote and local paths give the same vectors for the same model."""
        from unittest.mock import MagicMock, patch

        local_model = MagicMock()
        local_model.encode.side_effect = lambda t, **kw: (
            _vectors([t])[0] if isinstance(t, str) else _vectors(t)
        )
        with patch("services.embeddings._embedder", local_model), patch.object(emb, "is_remote", return_value=False):
            local_one = emb.embed_text("same query")
            local_many = emb.embed_batch(["one", "three"])
        remote(_handler())
        np.testing.assert_array_equal(emb.embed_text("same query"), local_one)
        np.testing.assert_array_equal(emb.embed_batch(["one", "three"]), local_many)


class TestRemoteFailures:
    def test_unreachable_service_is_embedding_unavailable(self, remote):
        def refuse(request):
            raise httpx.ConnectError("connection refused")

        remote(refuse)
        with pytest.raises(emb.EmbeddingModelUnavailable, match="embedder"):
            emb.embed_text("hello")

    def test_timeout_is_embedding_unavailable(self, remote):
        def slow(request):
            raise httpx.ReadTimeout("too slow")

        remote(slow)
        with pytest.raises(emb.EmbeddingModelUnavailable):
            emb.embed_text("hello")

    def test_service_error_message_is_passed_on(self, remote):
        remote(lambda r: httpx.Response(503, json={"detail": "model files are missing"}))
        with pytest.raises(emb.EmbeddingModelUnavailable, match="model files are missing"):
            emb.embed_text("hello")

    def test_wrong_key_is_a_clear_error(self, remote):
        remote(lambda r: httpx.Response(401, json={"detail": "Invalid or missing key"}))
        with pytest.raises(emb.EmbeddingModelUnavailable, match="key"):
            emb.embed_text("hello")

    def test_row_count_mismatch_is_rejected(self, remote):
        vecs = _vectors(["only one"])
        remote(
            lambda r: httpx.Response(
                200, json={"count": 1, "dim": 4, "vectors": base64.b64encode(vecs.tobytes()).decode()}
            )
        )
        with pytest.raises(emb.EmbeddingModelUnavailable, match="rows"):
            emb.embed_batch(["a", "b"])

    def test_failures_are_runtime_errors_so_existing_fallbacks_apply(self, remote):
        remote(lambda r: httpx.Response(500, text="oops"))
        with pytest.raises(RuntimeError):
            emb.embed_text("hello")

    def test_missing_key_in_the_environment_is_a_clear_error(self, remote, monkeypatch):
        monkeypatch.delenv("API_SECRET_KEY", raising=False)
        remote(_handler())
        with pytest.raises(emb.EmbeddingModelUnavailable, match="API_SECRET_KEY"):
            emb.embed_text("hello")


class TestClientModeIsLight:
    def test_embedding_through_the_service_never_imports_the_ml_stack(self):
        code = (
            "import sys, base64, httpx, numpy as np\n"
            "import services.embeddings as emb\n"
            "def handle(request):\n"
            "    v = np.ones((1, 4), dtype=np.float32)\n"
            "    return httpx.Response(200, json={'count': 1, 'dim': 4,\n"
            "        'vectors': base64.b64encode(v.tobytes()).decode()})\n"
            "emb._remote_client = httpx.Client(transport=httpx.MockTransport(handle))\n"
            "emb.embed_text('hello')\n"
            "bad = [m for m in ('torch', 'sentence_transformers', 'transformers') if m in sys.modules]\n"
            "sys.exit(1 if bad else 0)\n"
        )
        backend = str(pathlib.Path(__file__).resolve().parents[3])
        env = {**os.environ, "EMBEDDER_URL": URL, "API_SECRET_KEY": TOKEN}
        result = subprocess.run([sys.executable, "-c", code], cwd=backend, env=env, capture_output=True)
        assert result.returncode == 0, result.stderr.decode()
