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
from services.game_features import descriptor_tags

logger = logging.getLogger(__name__)

# v2: build_game_metadata_text filters generic Steam store categories
# (STEAM_FEATURE_TAGS) out of steam_tags before embedding — confirmed live,
# a game's real descriptors were routinely pushed past the old raw [:10]
# slice by "Single-player"/"Steam Achievements"/"Full controller support"
# etc. Nothing reads this constant automatically (the hourly embedding task
# gates on metadata_embedded_at, not this version) — it documents the
# change; re-embedding the existing catalog is a one-off backfill
# (backfill_metadata_embeddings, below), not triggered by this bump.
EMBEDDING_VERSION = "v2_minilm_filtered"  # metadata_embedding_version is String(20) — must stay <= 20 chars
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
        # Real community descriptors only — generic store categories
        # (Single-player, Steam Achievements, Full controller support, ...)
        # stripped first, same filter the Continue Playing nudge prompt
        # already uses, so a game's top tags here mean the same thing in
        # both places.
        tags = descriptor_tags(game.steam_tags)
        if tags:
            parts.append(" ".join(tags))
    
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


def backfill_metadata_embeddings(db: Session, game_ids: Optional[list[int]] = None) -> int:
    """
    One-time targeted backfill: re-embed already-embedded games now that
    build_game_metadata_text filters out generic Steam store categories
    (see EMBEDDING_VERSION's v2 comment above). The hourly embedding task
    only ever looks at games with metadata_embedded_at IS NULL — once a
    game has been embedded once, it's never revisited — so a text-builder
    change like this one needs an explicit backfill to actually reach the
    catalog. Same shape as igdb_catalog.py's backfill_version_parent/
    backfill_cover_url/backfill_artwork_url: a plain function, not a Celery
    task, not wired into sync_tasks.py, meant to be invoked once, manually,
    against the live database.

    Unlike those three, this isn't rate-limited by an external API — embed_
    text is local sentence-transformer inference — so it commits per game
    via the existing enrich_game_embedding (already does compute + overwrite
    + commit unconditionally) rather than batching network calls.
    """
    query = db.query(Game).filter(Game.metadata_embedding.isnot(None))
    if game_ids is not None:
        query = query.filter(Game.id.in_(game_ids))
    games = query.all()

    updated = 0
    for game in games:
        if enrich_game_embedding(game, db):
            updated += 1

    logger.info("Metadata embedding backfill: %d/%d games re-embedded", updated, len(games))
    return updated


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
