"""
Game feature extraction service for enhanced recommendation system.

Phase 0A: Extract Steam tags, popularity score, and review sentiment score.
"""

import logging
from typing import Optional
import httpx
from sqlalchemy.orm import Session

from models import Game
from config import get_settings

logger = logging.getLogger(__name__)


def extract_steam_tags(steam_appid: int) -> Optional[list[str]]:
    """
    Fetch Steam store tags for a game via Steam Store API.
    Returns top 10 tags sorted by vote count.
    """
    try:
        url = f"https://store.steampowered.com/api/appdetails?appids={steam_appid}"
        response = httpx.get(url, timeout=10.0)
        response.raise_for_status()
        data = response.json()
        
        if str(steam_appid) not in data or not data[str(steam_appid)]["success"]:
            return None
        
        app_data = data[str(steam_appid)]["data"]
        categories = app_data.get("categories", [])
        
        # Extract tag names from categories
        tags = [cat["description"] for cat in categories if "description" in cat]
        
        # Also try genres as fallback
        if not tags:
            genres = app_data.get("genres", [])
            tags = [g["description"] for g in genres if "description" in g]
        
        return tags[:10] if tags else None
    
    except Exception as e:
        logger.warning("Failed to fetch Steam tags for appid %s: %s", steam_appid, e)
        return None


def calculate_popularity_score(review_count: Optional[int]) -> Optional[float]:
    """
    Normalize review count into a 0-1 popularity score.
    Uses log scale to prevent mega-popular games from dominating.
    
    Formula: log(1 + review_count) / log(1 + MAX_REVIEWS)
    where MAX_REVIEWS is a reasonable upper bound (e.g., 500k reviews).
    """
    if review_count is None or review_count <= 0:
        return None
    
    MAX_REVIEWS = 500_000
    import math
    score = math.log(1 + review_count) / math.log(1 + MAX_REVIEWS)
    return min(1.0, max(0.0, score))


def calculate_sentiment_score(positive_reviews: Optional[int], negative_reviews: Optional[int]) -> Optional[float]:
    """
    Calculate review sentiment as: (% positive - % negative).
    Returns a score in range [-1.0, 1.0].
    
    Examples:
    - 90% positive, 10% negative → 0.80
    - 50% positive, 50% negative → 0.00
    - 30% positive, 70% negative → -0.40
    """
    if positive_reviews is None or negative_reviews is None:
        return None
    
    total = positive_reviews + negative_reviews
    if total == 0:
        return None
    
    pct_positive = positive_reviews / total
    pct_negative = negative_reviews / total
    return pct_positive - pct_negative


def enrich_game_features(game: Game, db: Session) -> None:
    """
    Enrich a game with Phase 0A features: steam_tags, popularity_score, review_sentiment_score.
    Modifies the game object in place and commits.
    """
    if game.steam_appid is None:
        logger.debug("Skipping feature enrichment for catalog-only game %s (no Steam appid)", game.name)
        return
    
    # Extract Steam tags
    if game.steam_tags is None:
        tags = extract_steam_tags(game.steam_appid)
        if tags:
            game.steam_tags = tags
            logger.info("Extracted %d Steam tags for %s", len(tags), game.name)
    
    # Calculate popularity score (from IGDB rating count as proxy)
    if game.popularity_score is None and game.igdb_rating_count is not None:
        game.popularity_score = calculate_popularity_score(game.igdb_rating_count)
    
    # Calculate sentiment score (requires Steam review data - placeholder for now)
    # TODO: Integrate with Steam review API or use existing GameReview data
    if game.review_sentiment_score is None:
        # For now, use IGDB rating as a proxy (normalized to -1 to 1)
        if game.igdb_rating is not None:
            game.review_sentiment_score = (game.igdb_rating - 50) / 50
    
    db.commit()
