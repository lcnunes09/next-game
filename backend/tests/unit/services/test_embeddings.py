"""
Unit tests for services/embeddings.py

Tests cover pure utility functions that do NOT require loading the model:
- vec_to_bytes / bytes_to_vec: round-trip serialisation
- cosine_sim: correct dot-product similarity values

The get_embedder / embed_text / embed_batch functions need the
sentence-transformers model which is not available in the test environment,
so they are tested via mocking.
"""
import numpy as np
import pytest
from unittest.mock import patch, MagicMock

from services.embeddings import vec_to_bytes, bytes_to_vec, cosine_sim


class TestVecRoundTrip:
    def test_roundtrip_preserves_values(self):
        original = np.array([0.1, 0.2, 0.3, -0.5, 1.0], dtype=np.float32)
        restored = bytes_to_vec(vec_to_bytes(original))
        np.testing.assert_allclose(original, restored, rtol=1e-6)

    def test_roundtrip_preserves_length(self):
        original = np.random.rand(384).astype(np.float32)
        restored = bytes_to_vec(vec_to_bytes(original))
        assert len(restored) == 384

    def test_bytes_output_is_bytes_type(self):
        vec = np.array([1.0, 2.0], dtype=np.float32)
        result = vec_to_bytes(vec)
        assert isinstance(result, bytes)

    def test_zero_vector_roundtrip(self):
        zero_vec = np.zeros(384, dtype=np.float32)
        restored = bytes_to_vec(vec_to_bytes(zero_vec))
        np.testing.assert_array_equal(zero_vec, restored)


class TestCosineSim:
    def test_identical_vectors_return_one(self):
        vec = np.array([1.0, 0.0, 0.0], dtype=np.float32)
        assert abs(cosine_sim(vec, vec) - 1.0) < 1e-6

    def test_orthogonal_vectors_return_zero(self):
        a = np.array([1.0, 0.0, 0.0], dtype=np.float32)
        b = np.array([0.0, 1.0, 0.0], dtype=np.float32)
        assert abs(cosine_sim(a, b)) < 1e-6

    def test_opposite_vectors_return_negative_one(self):
        a = np.array([1.0, 0.0], dtype=np.float32)
        b = np.array([-1.0, 0.0], dtype=np.float32)
        assert abs(cosine_sim(a, b) - (-1.0)) < 1e-6

    def test_similarity_is_commutative(self):
        a = np.array([0.6, 0.8], dtype=np.float32)
        b = np.array([0.8, 0.6], dtype=np.float32)
        assert abs(cosine_sim(a, b) - cosine_sim(b, a)) < 1e-6

    def test_return_value_is_float(self):
        a = np.array([1.0, 0.5], dtype=np.float32)
        b = np.array([0.5, 1.0], dtype=np.float32)
        result = cosine_sim(a, b)
        assert isinstance(result, float)


class TestEmbedTextMocked:
    """Test embed_text behaviour with a mocked SentenceTransformer."""

    def test_embed_text_returns_float32_array(self):
        mock_model = MagicMock()
        mock_model.encode.return_value = np.random.rand(384).astype(np.float64)

        with patch("services.embeddings._embedder", mock_model):
            from services.embeddings import embed_text
            result = embed_text("action RPG dark fantasy")

        assert result.dtype == np.float32
        assert result.shape == (384,)

    def test_embed_batch_returns_2d_array(self):
        mock_model = MagicMock()
        mock_model.encode.return_value = np.random.rand(3, 384).astype(np.float64)

        with patch("services.embeddings._embedder", mock_model):
            from services.embeddings import embed_batch
            result = embed_batch(["text1", "text2", "text3"])

        assert result.dtype == np.float32
        assert result.shape == (3, 384)


class TestGetEmbedder:
    def test_loads_model_on_first_call(self):
        import services.embeddings as emb
        saved = emb._embedder
        try:
            emb._embedder = None
            # SentenceTransformer is already a MagicMock stub from conftest;
            # just verify get_embedder() initialises and caches _embedder
            result = emb.get_embedder()
            assert result is not None
            assert emb._embedder is result
        finally:
            emb._embedder = saved

    def test_returns_cached_embedder_on_second_call(self):
        existing_model = MagicMock()
        with patch("services.embeddings._embedder", existing_model):
            from services.embeddings import get_embedder
            result = get_embedder()
        assert result is existing_model

    def test_raises_when_model_load_fails(self):
        import services.embeddings as emb
        saved = emb._embedder
        try:
            emb._embedder = None
            with patch("sentence_transformers.SentenceTransformer", side_effect=ImportError("no model")):
                with pytest.raises(ImportError):
                    emb.get_embedder()
        finally:
            emb._embedder = saved


@pytest.fixture
def fresh_embedder():
    """Reset the module-level singleton around a test, so each test sees a
    cold process and cannot leak a fake model into the next one."""
    import services.embeddings as emb
    saved = emb._embedder
    emb._embedder = None
    try:
        yield emb
    finally:
        emb._embedder = saved


class TestOfflineLoading:
    """specs/model-lifecycle.md Phase 1: runtime loads never touch the Hub."""

    def test_runtime_load_is_local_files_only(self, fresh_embedder):
        with patch("sentence_transformers.SentenceTransformer") as st:
            fresh_embedder.get_embedder()
        st.assert_called_once_with(fresh_embedder.MODEL_NAME, local_files_only=True)

    def test_missing_files_raise_actionable_error(self, fresh_embedder):
        missing = FileNotFoundError("Cannot find the requested files in the local cache")
        with patch("sentence_transformers.SentenceTransformer", side_effect=missing):
            with pytest.raises(fresh_embedder.EmbeddingModelUnavailable) as exc_info:
                fresh_embedder.get_embedder()
        message = str(exc_info.value)
        assert fresh_embedder.MODEL_NAME in message
        assert "docker compose build backend" in message
        # The original error stays attached for debugging.
        assert exc_info.value.__cause__ is missing

    def test_unavailable_error_is_a_runtime_error(self, fresh_embedder):
        # Callers that already catch RuntimeError/Exception keep working.
        assert issubclass(fresh_embedder.EmbeddingModelUnavailable, RuntimeError)

    def test_unexpected_errors_pass_through_unchanged(self, fresh_embedder):
        with patch("sentence_transformers.SentenceTransformer", side_effect=ValueError("bad config")):
            with pytest.raises(ValueError, match="bad config"):
                fresh_embedder.get_embedder()

    def test_failed_load_leaves_singleton_empty(self, fresh_embedder):
        with patch("sentence_transformers.SentenceTransformer", side_effect=FileNotFoundError()):
            with pytest.raises(fresh_embedder.EmbeddingModelUnavailable):
                fresh_embedder.get_embedder()
        assert fresh_embedder.is_loaded() is False


class TestDownloadModel:
    """The build-time download is the only code path allowed to reach the Hub."""

    def test_download_allows_network(self, fresh_embedder):
        with patch("sentence_transformers.SentenceTransformer") as st:
            fresh_embedder.download_model()
        st.assert_called_once_with(fresh_embedder.MODEL_NAME, local_files_only=False)

    def test_download_does_not_populate_runtime_singleton(self, fresh_embedder):
        # Build time and run time are separate processes; keeping them apart
        # here means a download can never mask a broken offline load.
        with patch("sentence_transformers.SentenceTransformer"):
            fresh_embedder.download_model()
        assert fresh_embedder.is_loaded() is False


class TestIsLoaded:
    def test_false_before_first_use(self, fresh_embedder):
        assert fresh_embedder.is_loaded() is False

    def test_true_after_load(self, fresh_embedder):
        with patch("sentence_transformers.SentenceTransformer"):
            fresh_embedder.get_embedder()
        assert fresh_embedder.is_loaded() is True
