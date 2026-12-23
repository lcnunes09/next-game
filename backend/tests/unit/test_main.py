"""Tests for main.py's app lifespan hook."""
from unittest.mock import patch

import pytest

from main import lifespan, app


class TestLifespan:
    @pytest.mark.asyncio
    async def test_warms_the_embedding_model_at_startup(self):
        """The sentence-transformer model should load once per worker at
        boot instead of stalling the first post-boot Discover/taste-profile
        request."""
        with patch("services.embeddings.get_embedder") as mock_get_embedder:
            async with lifespan(app):
                pass
        mock_get_embedder.assert_called_once()

    @pytest.mark.asyncio
    async def test_a_warmup_failure_does_not_block_startup(self):
        """get_embedder() itself re-raises on a real load failure — the
        warmup must swallow that, not take the whole app down. The model
        still lazy-loads correctly on first real use, same as today."""
        with patch("services.embeddings.get_embedder", side_effect=Exception("model load failed")):
            async with lifespan(app):
                pass  # must not raise

    @pytest.mark.asyncio
    async def test_startup_never_wakes_the_embedder_service(self, monkeypatch):
        """With an embedder service configured, no process holds the model, so
        startup neither loads it nor calls the service: /health must not
        depend on it, and an idle model must stay unloaded."""
        monkeypatch.setenv("EMBEDDER_URL", "http://embedder:8100")
        with patch("services.embeddings.get_embedder") as mock_get_embedder, patch(
            "services.embeddings.embed_batch"
        ) as mock_embed_batch:
            async with lifespan(app):
                pass
        mock_get_embedder.assert_not_called()
        mock_embed_batch.assert_not_called()
