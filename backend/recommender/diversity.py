"""
Diversity reranking using Maximal Marginal Relevance (MMR) and semantic similarity.

MMR balances relevance and diversity by iteratively selecting items that are:
1. Highly relevant to the user (high base score)
2. Dissimilar to already-selected items (low redundancy)

The λ (lambda) parameter controls the trade-off:
- λ = 1.0: pure relevance (no diversity penalty)
- λ = 0.5: balanced
- λ = 0.0: pure diversity (no relevance consideration)

Formula:
MMR = λ * relevance_score - (1 - λ) * max_similarity_to_selected

Diversity badges use semantic embeddings (sentence-transformers) instead of
naive string matching to understand relationships between genres/themes.

References:
- Carbonell & Goldstein (1998): "The Use of MMR, Diversity-Based Reranking for Reordering Documents and Producing Summaries"
- https://www.cs.cmu.edu/~jgc/publication/The_Use_MMR_Diversity_Based_LTMIR_1998.pdf
"""
import logging
import numpy as np
from typing import Any, Optional

logger = logging.getLogger(__name__)


def jaccard_similarity(set_a: set[str], set_b: set[str]) -> float:
    """
    Compute Jaccard similarity between two sets.
    
    J(A, B) = |A ∩ B| / |A ∪ B|
    
    Returns 0.0 if both sets are empty.
    """
    if not set_a and not set_b:
        return 0.0
    intersection = len(set_a & set_b)
    union = len(set_a | set_b)
    return intersection / union if union > 0 else 0.0


def compute_genre_similarity(genres_a: list[str], genres_b: list[str]) -> float:
    """
    Compute genre-based similarity using Jaccard index.
    
    Args:
        genres_a: List of genre strings for item A
        genres_b: List of genre strings for item B
    
    Returns:
        Jaccard similarity (0.0 to 1.0)
    """
    set_a = set(genres_a) if genres_a else set()
    set_b = set(genres_b) if genres_b else set()
    return jaccard_similarity(set_a, set_b)


def mmr_rerank(
    candidates: list[dict[str, Any]],
    lambda_param: float = 0.5,
    top_k: int = 20,
    genre_key: str = "genres",
    score_key: str = "score",
) -> list[dict[str, Any]]:
    """
    Rerank candidates using Maximal Marginal Relevance (MMR).
    
    Args:
        candidates: List of candidate items (dicts with score and genres)
        lambda_param: Trade-off parameter (0.0 = pure diversity, 1.0 = pure relevance)
        top_k: Number of items to select
        genre_key: Key for genre list in candidate dicts
        score_key: Key for relevance score in candidate dicts
    
    Returns:
        Reranked list of candidates (length = min(top_k, len(candidates)))
    
    Algorithm:
        1. Normalize all relevance scores to [0, 1]
        2. Select the highest-scoring item first
        3. For each remaining slot:
            a. For each unselected item, compute:
               MMR = λ * norm_score - (1 - λ) * max_similarity_to_selected
            b. Select the item with highest MMR
        4. Return selected items in order
    """
    if not candidates:
        return []
    
    # Clamp lambda to valid range
    lambda_param = max(0.0, min(1.0, lambda_param))
    
    # Normalize scores to [0, 1]
    scores = [c.get(score_key, 0.0) for c in candidates]
    min_score = min(scores)
    max_score = max(scores)
    score_range = max_score - min_score
    
    if score_range > 0:
        normalized_scores = [(s - min_score) / score_range for s in scores]
    else:
        # All scores are identical
        normalized_scores = [1.0] * len(candidates)
    
    # Initialize
    selected_indices: list[int] = []
    remaining_indices = set(range(len(candidates)))
    
    # Select first item (highest relevance score)
    first_idx = max(remaining_indices, key=lambda i: normalized_scores[i])
    selected_indices.append(first_idx)
    remaining_indices.remove(first_idx)
    
    logger.debug(
        "MMR reranking: λ=%.2f, candidates=%d, top_k=%d",
        lambda_param,
        len(candidates),
        top_k,
    )
    
    # Iteratively select remaining items
    while len(selected_indices) < top_k and remaining_indices:
        best_mmr = -float("inf")
        best_idx = None
        
        for idx in remaining_indices:
            relevance = normalized_scores[idx]
            genres_i = candidates[idx].get(genre_key, [])
            
            # Compute max similarity to already-selected items
            max_sim = 0.0
            for sel_idx in selected_indices:
                genres_j = candidates[sel_idx].get(genre_key, [])
                sim = compute_genre_similarity(genres_i, genres_j)
                max_sim = max(max_sim, sim)
            
            # MMR score
            mmr = lambda_param * relevance - (1 - lambda_param) * max_sim
            
            if mmr > best_mmr:
                best_mmr = mmr
                best_idx = idx
        
        if best_idx is not None:
            selected_indices.append(best_idx)
            remaining_indices.remove(best_idx)
        else:
            # Should not happen, but break to avoid infinite loop
            logger.warning("MMR reranking: no best_idx found, breaking early")
            break
    
    # Return selected items in order
    reranked = [candidates[i] for i in selected_indices]
    
    logger.info(
        "MMR reranking complete: selected %d items (λ=%.2f)",
        len(reranked),
        lambda_param,
    )
    
    return reranked


def cosine_similarity_vectors(vec_a: np.ndarray, vec_b: np.ndarray) -> float:
    """
    Compute cosine similarity between two vectors.
    
    Args:
        vec_a: First vector (numpy array)
        vec_b: Second vector (numpy array)
    
    Returns:
        Cosine similarity (0.0 to 1.0)
    """
    dot_product = np.dot(vec_a, vec_b)
    norm_a = np.linalg.norm(vec_a)
    norm_b = np.linalg.norm(vec_b)
    
    if norm_a == 0 or norm_b == 0:
        return 0.0
    
    return float(dot_product / (norm_a * norm_b))


def calculate_genre_exposure(
    user_genre_playcounts: dict[str, int],
    candidate_genres: list[str],
    total_played_games: int,
) -> float:
    """
    Calculate genre novelty based on how many games the user has played in each genre.
    
    Returns a score from 0.0 (very familiar genres) to 1.0 (completely new genres).
    
    Args:
        user_genre_playcounts: Dict mapping genre → number of games played
        candidate_genres: List of genres for the candidate game
        total_played_games: Total number of games the user has played
    
    Returns:
        Genre novelty score (0.0 = all genres heavily played, 1.0 = all genres new)
    """
    if not candidate_genres or total_played_games == 0:
        return 0.5  # Neutral if no data
    
    exposure_scores = []
    for genre in candidate_genres:
        games_in_genre = user_genre_playcounts.get(genre, 0)
        exposure = games_in_genre / total_played_games if total_played_games > 0 else 0.0
        novelty = 1.0 - exposure  # Invert: high exposure = low novelty
        exposure_scores.append(novelty)
    
    return sum(exposure_scores) / len(exposure_scores) if exposure_scores else 0.5


def calculate_playtime_novelty(
    user_genre_playtimes: dict[str, float],
    candidate_genres: list[str],
    total_playtime: float,
) -> float:
    """
    Calculate novelty based on playtime distribution across genres.
    
    Games from genres with little playtime are more novel.
    
    Args:
        user_genre_playtimes: Dict mapping genre → total hours played
        candidate_genres: List of genres for the candidate game
        total_playtime: Total hours played across all games
    
    Returns:
        Playtime novelty score (0.0 = genres with tons of playtime, 1.0 = barely touched genres)
    """
    if not candidate_genres or total_playtime == 0:
        return 0.5
    
    novelty_scores = []
    for genre in candidate_genres:
        hours_in_genre = user_genre_playtimes.get(genre, 0.0)
        # Normalize by total playtime, then invert
        playtime_ratio = hours_in_genre / total_playtime if total_playtime > 0 else 0.0
        novelty = 1.0 - min(playtime_ratio * 2.0, 1.0)  # Cap at 1.0, amplify small differences
        novelty_scores.append(novelty)
    
    return sum(novelty_scores) / len(novelty_scores) if novelty_scores else 0.5


def calculate_theme_rarity(
    user_themes_played: set[str],
    candidate_themes: list[str],
) -> float:
    """
    Calculate novelty based on theme rarity.
    
    Games with themes the user hasn't encountered are more novel.
    
    Args:
        user_themes_played: Set of all themes the user has played
        candidate_themes: List of themes for the candidate game
    
    Returns:
        Theme novelty score (0.0 = all themes familiar, 1.0 = all themes new)
    """
    if not candidate_themes:
        return 0.5
    
    new_themes = [t for t in candidate_themes if t not in user_themes_played]
    return len(new_themes) / len(candidate_themes)


def calculate_diversity_badge_multifactor(
    candidate_embedding: Optional[np.ndarray],
    user_taste_embedding: Optional[np.ndarray],
    candidate_genres: list[str],
    candidate_themes: list[str],
    user_genre_playcounts: dict[str, int],
    user_genre_playtimes: dict[str, float],
    user_themes_played: set[str],
    total_played_games: int,
    total_playtime: float,
    threshold_familiar: float = 0.65,
    threshold_hidden: float = 0.35,
) -> tuple[str, Optional[float]]:
    """
    Assign diversity badge using multi-factor scoring.
    
    Combines 4 signals:
    1. Semantic similarity (40% weight) - embedding cosine similarity
    2. Genre exposure (30% weight) - how many games played in these genres
    3. Playtime distribution (20% weight) - how much time spent in these genres
    4. Theme rarity (10% weight) - how many new themes
    
    Args:
        candidate_embedding: 384-dim game metadata embedding
        user_taste_embedding: 384-dim user taste profile embedding
        candidate_genres: List of genres for the candidate game
        candidate_themes: List of themes for the candidate game
        user_genre_playcounts: Dict mapping genre → number of games played
        user_genre_playtimes: Dict mapping genre → total hours played
        user_themes_played: Set of all themes the user has played
        total_played_games: Total number of games the user has played
        total_playtime: Total hours played across all games
        threshold_familiar: Score >= this → "Familiar" (default 0.65)
        threshold_hidden: Score < this → "Hidden gem" (default 0.35)
    
    Returns:
        (badge, diversity_score) where badge is one of:
        - "Familiar": High familiarity (>= 0.65)
        - "New territory": Moderate novelty (0.35-0.65)
        - "Hidden gem": High novelty (< 0.35)
        - "Insufficient data": Missing embeddings
        
        diversity_score is the weighted multi-factor score (0.0-1.0), or None if insufficient data.
    """
    if candidate_embedding is None or user_taste_embedding is None:
        return ("Insufficient data", None)
    
    # 1. Semantic similarity (40% weight) - INVERTED so high similarity = high score
    semantic_sim = cosine_similarity_vectors(candidate_embedding, user_taste_embedding)
    semantic_score = semantic_sim  # High similarity = familiar
    
    # 2. Genre exposure (30% weight) - INVERTED so low exposure = high novelty
    genre_novelty = calculate_genre_exposure(user_genre_playcounts, candidate_genres, total_played_games)
    genre_score = 1.0 - genre_novelty  # Invert: high novelty = low familiarity
    
    # 3. Playtime distribution (20% weight) - INVERTED
    playtime_novelty = calculate_playtime_novelty(user_genre_playtimes, candidate_genres, total_playtime)
    playtime_score = 1.0 - playtime_novelty  # Invert: high novelty = low familiarity
    
    # 4. Theme rarity (10% weight) - INVERTED
    theme_novelty = calculate_theme_rarity(user_themes_played, candidate_themes)
    theme_score = 1.0 - theme_novelty  # Invert: high novelty = low familiarity
    
    # Weighted average (all scores now represent "familiarity")
    diversity_score = (
        0.40 * semantic_score +
        0.30 * genre_score +
        0.20 * playtime_score +
        0.10 * theme_score
    )
    
    # Assign badge based on familiarity score
    if diversity_score >= threshold_familiar:
        badge = "Familiar"
    elif diversity_score >= threshold_hidden:
        badge = "New territory"
    else:
        badge = "Hidden gem"
    
    return (badge, diversity_score)


def calculate_diversity_badge_semantic(
    candidate_embedding: Optional[np.ndarray],
    user_taste_embedding: Optional[np.ndarray],
    similarity_threshold_familiar: float = 0.6,
    similarity_threshold_new: float = 0.3,
) -> tuple[str, Optional[float]]:
    """
    Assign diversity badge using semantic embeddings only (legacy function).
    
    Uses cosine similarity between game metadata embedding and user taste profile embedding.
    This understands semantic relationships (e.g., "Roguelike" ≈ "Procedural generation").
    
    Args:
        candidate_embedding: 384-dim game metadata embedding (or None if not embedded)
        user_taste_embedding: 384-dim user taste profile embedding (or None if no played games)
        similarity_threshold_familiar: Cosine >= this → "Familiar" (default 0.6)
        similarity_threshold_new: Cosine <= this → "Hidden gem" (default 0.3)
    
    Returns:
        (badge, similarity_score) where badge is one of:
        - "Familiar": High semantic similarity (>= 0.6)
        - "New territory": Moderate similarity (0.3-0.6)
        - "Hidden gem": Low similarity (< 0.3)
        - "Insufficient data": Missing embeddings
        
        similarity_score is None if embeddings are missing.
    """
    if candidate_embedding is None or user_taste_embedding is None:
        return ("Insufficient data", None)
    
    similarity = cosine_similarity_vectors(candidate_embedding, user_taste_embedding)
    
    if similarity >= similarity_threshold_familiar:
        badge = "Familiar"
    elif similarity >= similarity_threshold_new:
        badge = "New territory"
    else:
        badge = "Hidden gem"
    
    return (badge, similarity)


def calculate_diversity_badge(
    candidate_genres: list[str],
    candidate_themes: list[str],
    user_top_genres: list[str],
    user_top_themes: list[str],
    similarity_threshold_familiar: float = 0.4,
    similarity_threshold_new: float = 0.15,
) -> str:
    """
    Assign a diversity badge to a candidate game based on genre+theme overlap with user's top genres+themes.
    
    Args:
        candidate_genres: List of genres for the candidate game
        candidate_themes: List of themes for the candidate game
        user_top_genres: List of user's most-played genres (top 10)
        user_top_themes: List of user's most-played themes (top 10)
        similarity_threshold_familiar: Jaccard >= this → "Familiar" (default 0.4 = 40%+ overlap)
        similarity_threshold_new: Jaccard <= this → "Hidden gem" (default 0.15 = <15% overlap)
    
    Returns:
        One of: "Familiar", "New territory", "Hidden gem"
    
    Logic:
        - Familiar: High overlap with user's top genres+themes (safe pick, 40%+)
        - New territory: Moderate overlap (exploration, 15-40%)
        - Hidden gem: Low/no overlap (serendipity, <15%)
    """
    # Combine genres and themes for richer similarity signal
    candidate_tags = set(candidate_genres + candidate_themes)
    user_tags = set(user_top_genres + user_top_themes)
    
    if not candidate_tags:
        return "New territory"  # Default for games with no metadata
    
    if not user_tags:
        logger.warning("No user tags (genres+themes) provided for badge calculation - returning 'Hidden gem'")
        return "Hidden gem"
    
    similarity = jaccard_similarity(candidate_tags, user_tags)
    
    if similarity >= similarity_threshold_familiar:
        badge = "Familiar"
    elif similarity <= similarity_threshold_new:
        badge = "Hidden gem"
    else:
        badge = "New territory"
    
    return badge
