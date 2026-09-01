"""
Unit tests for game metadata embedding service (services/game_embeddings.py).

Tests:
- build_game_metadata_text() - text construction from game metadata
- embed_game_metadata() - embedding generation
- enrich_game_embedding() - database persistence
- get_game_embedding() - retrieval
"""
import pytest
import numpy as np
from datetime import datetime, timezone
from unittest.mock import patch, MagicMock
from sqlalchemy.orm import Session

from services.game_embeddings import (
    build_game_metadata_text,
    embed_game_metadata,
    enrich_game_embedding,
    get_game_embedding,
    EMBEDDING_VERSION,
    MIN_WORDS_REQUIRED,
)
from models import Game


class TestBuildGameMetadataText:
    def test_combines_genres_themes_tags_and_description(self):
        game = MagicMock(spec=Game)
        game.genres = ["Action", "RPG"]
        game.themes = ["Fantasy", "Open World"]
        game.steam_tags = ["Singleplayer", "Story Rich", "Great Soundtrack"]
        game.description = "An epic adventure in a fantasy world with dragons and magic."
        
        text = build_game_metadata_text(game)
        
        assert "Action" in text
        assert "RPG" in text
        assert "Fantasy" in text
        assert "Open World" in text
        assert "Singleplayer" in text
        assert "Story Rich" in text
        assert "Great Soundtrack" in text
        assert "epic adventure" in text

    def test_uses_only_top_10_tags(self):
        game = MagicMock(spec=Game)
        game.genres = []
        game.themes = []
        game.steam_tags = [f"Tag{i}" for i in range(20)]
        game.description = None
        
        text = build_game_metadata_text(game)
        
        # Should only include first 10 tags
        assert "Tag0" in text
        assert "Tag9" in text
        assert "Tag10" not in text
        assert "Tag19" not in text

    def test_truncates_description_to_200_chars(self):
        game = MagicMock(spec=Game)
        game.genres = []
        game.themes = []
        game.steam_tags = []
        game.description = "A" * 300
        
        text = build_game_metadata_text(game)

        # Description should be present, truncated to 200 chars — not just
        # absent (a length check alone would pass even if description were
        # silently dropped entirely, which is exactly the bug this guards).
        assert "A" in text
        assert len(text) == 200

    def test_handles_missing_metadata_gracefully(self):
        game = MagicMock(spec=Game)
        game.genres = None
        game.themes = None
        game.steam_tags = None
        game.description = None
        
        text = build_game_metadata_text(game)
        
        assert text == ""

    def test_handles_empty_lists(self):
        game = MagicMock(spec=Game)
        game.genres = []
        game.themes = []
        game.steam_tags = []
        game.description = ""
        
        text = build_game_metadata_text(game)
        
        assert text == ""


class TestEmbedGameMetadata:
    def test_returns_embedding_for_sufficient_data(self):
        game = MagicMock(spec=Game)
        game.name = "Portal 2"
        game.genres = ["Puzzle", "Platform"]
        game.themes = ["Science"]
        game.steam_tags = []
        game.description = None
        
        mock_embedding = np.random.rand(384).astype(np.float32)
        
        with patch("services.game_embeddings.embed_text", return_value=mock_embedding):
            embedding = embed_game_metadata(game)
            
            assert embedding is not None
            assert embedding.shape == (384,)
            assert embedding.dtype == np.float32

    def test_returns_none_for_insufficient_data(self):
        game = MagicMock(spec=Game)
        game.name = "Game"
        game.genres = ["Action"]  # Only 1 word
        game.themes = None
        game.steam_tags = None
        game.description = None
        
        embedding = embed_game_metadata(game)
        
        assert embedding is None

    def test_returns_none_when_word_count_below_minimum(self):
        game = MagicMock(spec=Game)
        game.name = "Game"
        game.genres = []
        game.themes = []
        game.steam_tags = []
        game.description = "A"  # Only 1 word
        
        embedding = embed_game_metadata(game)
        
        assert embedding is None

    def test_handles_embedding_failure_gracefully(self):
        game = MagicMock(spec=Game)
        game.name = "Portal 2"
        game.genres = ["Puzzle", "Platform"]
        game.themes = []
        game.steam_tags = []
        game.description = None
        
        with patch("services.game_embeddings.embed_text", side_effect=Exception("Embedding failed")):
            embedding = embed_game_metadata(game)
            
            assert embedding is None


class TestEnrichGameEmbedding:
    def test_saves_embedding_to_database(self, db: Session):
        from tests.conftest import make_game
        
        game = make_game(db, steam_appid=570, name="Dota 2")
        game.genres = ["MOBA", "Strategy"]
        game.themes = ["Fantasy"]
        
        mock_embedding = np.random.rand(384).astype(np.float32)
        
        with patch("services.game_embeddings.embed_game_metadata", return_value=mock_embedding):
            success = enrich_game_embedding(game, db)
            
            assert success is True
            assert game.metadata_embedding is not None
            assert game.metadata_embedding_version == EMBEDDING_VERSION
            assert game.metadata_embedded_at is not None

    def test_returns_false_when_insufficient_data(self, db: Session):
        from tests.conftest import make_game

        game = make_game(db, steam_appid=570, name="Game")
        game.genres = []
        game.themes = []

        with patch("services.game_embeddings.embed_game_metadata", return_value=None):
            success = enrich_game_embedding(game, db)

            assert success is False
            assert game.metadata_embedding is None

    def test_marks_metadata_embedded_at_even_on_failure(self, db: Session):
        """Confirmed live: without this, a game with permanently
        insufficient metadata matched games_needing_embeddings' filter
        forever — the query kept re-selecting the exact same unresolvable
        games every run (1.7M+ reprocessed, 151 genuinely new embeddings,
        one real backfill attempt) instead of ever reaching new ones."""
        from tests.conftest import make_game

        game = make_game(db, steam_appid=570, name="Game")
        game.genres = []
        game.themes = []
        assert game.metadata_embedded_at is None

        with patch("services.game_embeddings.embed_game_metadata", return_value=None):
            enrich_game_embedding(game, db)

        assert game.metadata_embedded_at is not None

    def test_converts_numpy_array_to_bytes(self, db: Session):
        from tests.conftest import make_game
        from services.embeddings import bytes_to_vec
        
        game = make_game(db, steam_appid=570, name="Dota 2")
        game.genres = ["MOBA", "Strategy"]
        
        mock_embedding = np.array([0.1, 0.2, 0.3] * 128, dtype=np.float32)  # 384-dim
        
        with patch("services.game_embeddings.embed_game_metadata", return_value=mock_embedding):
            success = enrich_game_embedding(game, db)
            
            assert success is True
            # Verify we can convert back
            retrieved = bytes_to_vec(game.metadata_embedding)
            assert retrieved.shape == (384,)
            np.testing.assert_array_almost_equal(retrieved, mock_embedding)


class TestGetGameEmbedding:
    def test_returns_embedding_when_exists(self, db: Session):
        from tests.conftest import make_game
        from services.embeddings import vec_to_bytes
        
        game = make_game(db, steam_appid=570, name="Dota 2")
        
        # Set embedding
        original_embedding = np.random.rand(384).astype(np.float32)
        game.metadata_embedding = vec_to_bytes(original_embedding)
        db.commit()
        
        retrieved = get_game_embedding(game)
        
        assert retrieved is not None
        assert retrieved.shape == (384,)
        np.testing.assert_array_almost_equal(retrieved, original_embedding)

    def test_returns_none_when_no_embedding(self, db: Session):
        from tests.conftest import make_game
        
        game = make_game(db, steam_appid=570, name="Dota 2")
        game.metadata_embedding = None
        
        retrieved = get_game_embedding(game)
        
        assert retrieved is None
