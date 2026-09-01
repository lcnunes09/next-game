"""
Game metadata embedding service for semantic similarity.

Uses sentence-transformers (all-MiniLM-L6-v2) to embed game metadata
(genres, themes, tags, description) for semantic diversity badge calculation.
"""
import logging
import numpy as np
from typing import Optional
from datetime import datetime, timezone
from sqlalchemy.orm import Session

from models import Game
from services.embeddings import embed_text, vec_to_bytes, bytes_to_vec

logger = logging.getLogger(__name__)

EMBEDDING_VERSION = "v1_minilm"
MIN_WORDS_REQUIRED = 2  # Minimum words needed for meaningful embedding (genre names count as meaningful)


def build_game_metadata_text(game: Game) -> str:
    """
    Build rich text representation of game for embedding.
    
    Combines genres, themes, Steam tags, and summary into a single text string.
    
    Args:
        game: Game object with metadata
    
    Returns:
        Text string for embedding (empty if insufficient data)
    """
    parts = []
    
    if game.genres:
        parts.append(" ".join(game.genres))
    
    if game.themes:
        parts.append(" ".join(game.themes))
    
    if game.steam_tags:
        # Use top 10 tags only (most relevant)
        parts.append(" ".join(game.steam_tags[:10]))
    
    # IGDB description (if available - not all games have it)
    if game.description:
        # Use first 200 characters of the description
        description_snippet = game.description[:200].strip()
        if description_snippet:
            parts.append(description_snippet)
    
    return " ".join(parts)


def embed_game_metadata(game: Game) -> Optional[np.ndarray]:
    """
    Embed game metadata using sentence-transformers.
    
    Returns None if insufficient data (< 3 words).
    
    Args:
        game: Game object with metadata
    
    Returns:
        384-dim numpy array, or None if insufficient data
    """
    text = build_game_metadata_text(game)
    
    # Check if we have enough data
    word_count = len(text.split())
    if word_count < MIN_WORDS_REQUIRED:
        logger.debug(
            "Game '%s' has insufficient metadata for embedding (%d words, need %d)",
            game.name,
            word_count,
            MIN_WORDS_REQUIRED,
        )
        return None
    
    try:
        embedding = embed_text(text)
        logger.debug(
            "Embedded game '%s' metadata (%d words → 384-dim vector)",
            game.name,
            word_count,
        )
        return embedding
    except Exception as e:
        logger.warning("Failed to embed game '%s': %s", game.name, e)
        return None


def enrich_game_embedding(game: Game, db: Session) -> bool:
    """
    Embed game metadata and save to database.

    Args:
        game: Game object to enrich
        db: Database session

    Returns:
        True if embedding was successful and saved, False if insufficient data
    """
    embedding = embed_game_metadata(game)

    if embedding is None:
        # Attempt made, even though it didn't produce an embedding — mark
        # it anyway. Confirmed live: leaving this untouched meant a game
        # with permanently insufficient metadata (no genres/themes/tags/
        # description at all) matched games_needing_embeddings' `metadata_
        # embedding IS NULL` filter forever, so the task's limited batch
        # kept re-selecting the exact same unresolvable games every run
        # instead of ever reaching new ones — the same "spins in place"
        # failure class already fixed for Steam tags (steam_tags = [] on
        # a failed lookup) and reviews (reviews_exhausted_at).
        game.metadata_embedded_at = datetime.now(timezone.utc)
        db.commit()
        return False

    # Save to database
    game.metadata_embedding = vec_to_bytes(embedding)
    game.metadata_embedding_version = EMBEDDING_VERSION
    game.metadata_embedded_at = datetime.now(timezone.utc)
    db.commit()

    logger.info(
        "Enriched game '%s' (appid %s) with metadata embedding",
        game.name,
        game.steam_appid,
    )
    return True


def get_game_embedding(game: Game) -> Optional[np.ndarray]:
    """
    Get game's metadata embedding if it exists.
    
    Args:
        game: Game object
    
    Returns:
        384-dim numpy array, or None if not embedded yet
    """
    if game.metadata_embedding is None:
        return None
    
    return bytes_to_vec(game.metadata_embedding)
