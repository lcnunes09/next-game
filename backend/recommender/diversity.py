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


def compute_content_redundancy_similarity(
    genres_a: list[str],
    themes_a: list[str],
    tags_a: list[str],
    genres_b: list[str],
    themes_b: list[str],
    tags_b: list[str],
    genre_weight: float = 0.5,
    theme_weight: float = 0.3,
    tag_weight: float = 0.2,
) -> float:
    """
    Weighted blend of per-facet Jaccard similarity across genres, themes,
    and Steam community tags — richer than genre-only similarity, whose
    small vocabulary (23 genres total) meant two only-loosely-related
    games sharing one genre already looked "very similar" to MMR, driving
    an oversized diversity penalty. Themes (21) and tags (much larger,
    mechanic/difficulty-specific — "Souls-like", "Roguelike") discriminate
    more finely. Each facet missing on both sides contributes 0, not a
    division error (jaccard_similarity's own empty-set handling).
    """
    return (
        genre_weight * compute_genre_similarity(genres_a, genres_b)
        + theme_weight * jaccard_similarity(set(themes_a or []), set(themes_b or []))
        + tag_weight * jaccard_similarity(set(tags_a or []), set(tags_b or []))
    )


def mmr_rerank(
    candidates: list[dict[str, Any]],
    lambda_param: float = 0.5,
    top_k: int = 20,
    genre_key: str = "genres",
    score_key: str = "score",
    theme_key: Optional[str] = None,
    tags_key: Optional[str] = None,
    genre_cap_ratio: Optional[float] = None,
) -> list[dict[str, Any]]:
    """
    Rerank candidates using Maximal Marginal Relevance (MMR).

    Args:
        candidates: List of candidate items (dicts with score and genres)
        lambda_param: Trade-off parameter (0.0 = pure diversity, 1.0 = pure relevance)
        top_k: Number of items to select
        genre_key: Key for genre list in candidate dicts
        score_key: Key for relevance score in candidate dicts
        theme_key: Key for theme list in candidate dicts. When given together
            with tags_key, redundancy similarity blends genres+themes+tags
            (compute_content_redundancy_similarity) instead of genre-only
            Jaccard. Omitting either (the default) preserves the exact
            prior genre-only behavior.
        tags_key: Key for community-tag list in candidate dicts. See theme_key.
        genre_cap_ratio: When set, a "gentle" cap replacing the effective
            genre-ban the old pure-similarity penalty produced — once a
            primary genre (candidates[i][genre_key][0], skipped when a
            candidate has no genres) already has roughly
            top_k * genre_cap_ratio selected items, an additional small
            penalty discourages (does not forbid) picking more of it.
            None (the default) applies no cap.

    Returns:
        Reranked list of candidates (length = min(top_k, len(candidates)))

    Algorithm:
        1. Normalize all relevance scores to [0, 1]
        2. Select the highest-scoring item first
        3. For each remaining slot:
            a. For each unselected item, compute:
               MMR = λ * norm_score - (1 - λ) * max_similarity_to_selected
                     [- genre_cap_penalty]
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

    use_content_redundancy = theme_key is not None and tags_key is not None

    def _similarity(i: int, j: int) -> float:
        if use_content_redundancy:
            return compute_content_redundancy_similarity(
                candidates[i].get(genre_key, []), candidates[i].get(theme_key, []), candidates[i].get(tags_key, []),
                candidates[j].get(genre_key, []), candidates[j].get(theme_key, []), candidates[j].get(tags_key, []),
            )
        return compute_genre_similarity(candidates[i].get(genre_key, []), candidates[j].get(genre_key, []))

    def _primary_genre(i: int) -> Optional[str]:
        genres = candidates[i].get(genre_key, [])
        return genres[0] if genres else None

    # Initialize
    selected_indices: list[int] = []
    remaining_indices = set(range(len(candidates)))
    selected_genre_counts: dict[str, int] = {}
    genre_cap = (top_k * genre_cap_ratio) if genre_cap_ratio is not None else None

    # Select first item (highest relevance score)
    first_idx = max(remaining_indices, key=lambda i: normalized_scores[i])
    selected_indices.append(first_idx)
    remaining_indices.remove(first_idx)
    if genre_cap is not None:
        primary = _primary_genre(first_idx)
        if primary is not None:
            selected_genre_counts[primary] = selected_genre_counts.get(primary, 0) + 1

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

            # Compute max similarity to already-selected items
            max_sim = 0.0
            for sel_idx in selected_indices:
                sim = _similarity(idx, sel_idx)
                max_sim = max(max_sim, sim)

            # MMR score
            mmr = lambda_param * relevance - (1 - lambda_param) * max_sim

            if genre_cap is not None:
                primary = _primary_genre(idx)
                if primary is not None and selected_genre_counts.get(primary, 0) > genre_cap:
                    over_by = selected_genre_counts[primary] - genre_cap
                    mmr -= 0.05 * over_by

            if mmr > best_mmr:
                best_mmr = mmr
                best_idx = idx

        if best_idx is not None:
            selected_indices.append(best_idx)
            remaining_indices.remove(best_idx)
            if genre_cap is not None:
                primary = _primary_genre(best_idx)
                if primary is not None:
                    selected_genre_counts[primary] = selected_genre_counts.get(primary, 0) + 1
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



