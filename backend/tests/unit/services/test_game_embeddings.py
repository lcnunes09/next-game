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
    backfill_metadata_embeddings,
    build_game_metadata_text,
    embed_game_metadata,
    enrich_game_embedding,
    get_game_embedding,
    EMBEDDING_VERSION,
    MIN_WORDS_REQUIRED,
)
from models import Game


def test_embedding_version_fits_its_db_column():
    """Confirmed live: a too-long EMBEDDING_VERSION broke every successful
    re-embed with a StringDataRightTruncation error, only surfacing once
    the one-time backfill actually tried to persist a row — models.py's
    metadata_embedding_version is String(20)."""
    assert len(EMBEDDING_VERSION) <= 20


class TestBuildGameMetadataText:
    def test_combines_genres_themes_tags_and_description(self):
        game = MagicMock(spec=Game)
        game.genres = ["Action", "RPG"]
        game.themes = ["Fantasy", "Open World"]
        # "Atmospheric" not "Singleplayer" — the latter is itself a
        # STEAM_FEATURE_TAGS member and would be filtered out (see the
        # dedicated filtering tests below), which isn't what this test is
        # about.
        game.steam_tags = ["Atmospheric", "Story Rich", "Great Soundtrack"]
        game.description = "An epic adventure in a fantasy world with dragons and magic."
        
        text = build_game_metadata_text(game)
        
        assert "Action" in text
        assert "RPG" in text
        assert "Fantasy" in text
        assert "Open World" in text
        assert "Atmospheric" in text
        assert "Story Rich" in text
        assert "Great Soundtrack" in text
        assert "epic adventure" in text

    def test_filters_generic_store_categories_before_slicing(self):
        # Confirmed live (Terraria, then Minishoot' Adventures): SteamSpy's
        # vote-ranked tag list puts generic store categories ahead of real
        # descriptors often enough that a raw slice loses the descriptors
        # entirely — descriptor_tags (services/game_features.py) exists to
        # strip these before any limit is applied.
        game = MagicMock(spec=Game)
        game.genres = []
        game.themes = []
        game.steam_tags = [
            "Single-player", "Multi-player", "PvP", "Online PvP", "Co-op",
            "Online Co-op", "Steam Achievements", "Full controller support",
            "Sandbox", "Survival", "Crafting", "Open World",
        ]
        game.description = None

        text = build_game_metadata_text(game)

        assert "Sandbox" in text
        assert "Survival" in text
        assert "Crafting" in text
        assert "Open World" in text
        assert "Single-player" not in text
        assert "Steam Achievements" not in text
        assert "Full controller support" not in text

    def test_reproduces_the_live_minishoot_bug_and_confirms_the_fix(self):
        # The exact tag list stored for Minishoot' Adventures when "a cozy
        # game" recommended it — a twin-stick shooter — because none of
        # these real descriptors survived a raw [:10] slice.
        game = MagicMock(spec=Game)
        game.genres = ["Shooter", "Role-playing (RPG)", "Adventure", "Indie"]
        game.themes = ["Action"]
        game.steam_tags = [
            "Single-player", "Steam Achievements", "Full controller support",
            "Gamepad Recommended", "DualShock Controller Support",
            "DualShock Controller Support", "DualSense Controller Support",
            "DualSense Controller Support", "Steam Cloud", "Stats",
        ]
        game.description = (
            "Minishoot' is a cute and unique adventure game that mixes up open "
            "exploration with crispy twin-stick shooter action."
        )

        text = build_game_metadata_text(game)

        assert "Shooter" in text
        for feature_tag in ("Single-player", "Steam Achievements", "Full controller support", "Steam Cloud", "Stats"):
            assert feature_tag not in text

    def test_caps_descriptor_tags_at_eight(self):
        game = MagicMock(spec=Game)
        game.genres = []
        game.themes = []
        game.steam_tags = [f"Descriptor{i}" for i in range(12)]
        game.description = None

        text = build_game_metadata_text(game)

        assert "Descriptor0" in text
        assert "Descriptor7" in text
        assert "Descriptor8" not in text
        assert "Descriptor11" not in text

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


class TestBackfillMetadataEmbeddings:
    """One-time backfill (see EMBEDDING_VERSION's v2 comment) — reuses
    enrich_game_embedding unconditionally, so these tests focus on the
    query scope, not the embedding logic itself (already covered above)."""

    def test_only_processes_games_with_an_existing_embedding(self, db: Session):
        from tests.conftest import make_game
        from services.embeddings import vec_to_bytes

        already_embedded = make_game(db, steam_appid=1, name="Embedded")
        already_embedded.metadata_embedding = vec_to_bytes(np.zeros(384, dtype=np.float32))
        db.commit()
        never_embedded = make_game(db, steam_appid=2, name="Never Embedded")
        never_embedded.metadata_embedding = None
        db.commit()

        with patch("services.game_embeddings.embed_game_metadata", return_value=np.ones(384, dtype=np.float32)):
            updated = backfill_metadata_embeddings(db)

        assert updated == 1

    def test_respects_an_optional_game_ids_scope(self, db: Session):
        from tests.conftest import make_game
        from services.embeddings import vec_to_bytes

        vec = vec_to_bytes(np.zeros(384, dtype=np.float32))
        a = make_game(db, steam_appid=1, name="A")
        a.metadata_embedding = vec
        b = make_game(db, steam_appid=2, name="B")
        b.metadata_embedding = vec
        db.commit()

        with patch("services.game_embeddings.embed_game_metadata", return_value=np.ones(384, dtype=np.float32)):
            updated = backfill_metadata_embeddings(db, game_ids=[a.id])

        assert updated == 1

    def test_zero_matching_rows_returns_zero_without_error(self, db: Session):
        assert backfill_metadata_embeddings(db) == 0

    def test_counts_only_successful_re_embeddings(self, db: Session):
        from tests.conftest import make_game
        from services.embeddings import vec_to_bytes

        game = make_game(db, steam_appid=1, name="Insufficient Data Now")
        game.metadata_embedding = vec_to_bytes(np.zeros(384, dtype=np.float32))
        db.commit()

        with patch("services.game_embeddings.embed_game_metadata", return_value=None):
            updated = backfill_metadata_embeddings(db)

        assert updated == 0
        assert game.metadata_embedded_at is not None
