"""
Recommendation validation metrics (see specs/enhanced-recommendations.md Phase 2).
Temporal split, nDCG, MRR, diversity, genre coverage.
"""
import logging
import numpy as np
from datetime import datetime
from typing import Optional

logger = logging.getLogger(__name__)


def temporal_split(
    interactions: list[dict],
    split_ratio: float = 0.8,
) -> tuple[list[dict], list[dict]]:
    """
    Split interactions by timestamp into train/test sets.
    
    Args:
        interactions: List of dicts with 'timestamp' field
        split_ratio: Fraction of data for training (0-1)
    
    Returns:
        train: Training interactions (older)
        test: Test interactions (newer)
    """
    if not interactions:
        return [], []
    
    # Sort by timestamp
    sorted_interactions = sorted(interactions, key=lambda x: x["timestamp"])
    
    # Split at ratio
    split_idx = int(len(sorted_interactions) * split_ratio)
    train = sorted_interactions[:split_idx]
    test = sorted_interactions[split_idx:]
    
    return train, test


def calculate_ndcg(
    y_true: list[int],
    y_pred: list[float],
    k: int = 10,
) -> float:
    """
    Calculate Normalized Discounted Cumulative Gain at k.
    
    Args:
        y_true: Binary relevance labels (1 = relevant, 0 = not relevant)
        y_pred: Predicted scores (higher = more likely to be relevant)
        k: Number of top items to consider
    
    Returns:
        nDCG@k score (0-1, higher is better)
    """
    if not y_true or not y_pred:
        return 0.0
    
    # Sort by predicted scores (descending)
    sorted_indices = np.argsort(y_pred)[::-1]
    y_true_sorted = np.array(y_true)[sorted_indices]
    
    # Truncate to top k
    y_true_k = y_true_sorted[:k]
    
    # DCG: sum of (relevance / log2(position + 1))
    dcg = 0.0
    for i, rel in enumerate(y_true_k):
        dcg += rel / np.log2(i + 2)
    
    # IDCG: DCG of perfect ranking
    y_true_ideal = sorted(y_true, reverse=True)[:k]
    idcg = 0.0
    for i, rel in enumerate(y_true_ideal):
        idcg += rel / np.log2(i + 2)
    
    if idcg == 0:
        return 0.0
    
    ndcg = dcg / idcg
    return round(ndcg, 4)


def calculate_mrr(
    y_true: list[int],
    y_pred: list[float],
) -> float:
    """
    Calculate Mean Reciprocal Rank.
    
    Args:
        y_true: Binary relevance labels
        y_pred: Predicted scores
    
    Returns:
        MRR score (0-1, higher is better)
    """
    if not y_true or not y_pred:
        return 0.0
    
    # Sort by predicted scores (descending)
    sorted_indices = np.argsort(y_pred)[::-1]
    y_true_sorted = np.array(y_true)[sorted_indices]
    
    # Find first relevant item
    for i, rel in enumerate(y_true_sorted):
        if rel == 1:
            return round(1.0 / (i + 1), 4)
    
    return 0.0


def calculate_intra_list_diversity(
    recommendations: list[dict],
) -> float:
    """
    Calculate average pairwise dissimilarity within recommendation list.
    
    Args:
        recommendations: List of dicts with 'genres' field
    
    Returns:
        Diversity score (0-1, higher = more diverse)
    """
    if len(recommendations) <= 1:
        return 0.0
    
    # Calculate pairwise Jaccard distance
    dissimilarities = []
    
    for i in range(len(recommendations)):
        for j in range(i + 1, len(recommendations)):
            genres_i = set(recommendations[i].get("genres", []))
            genres_j = set(recommendations[j].get("genres", []))
            
            if not genres_i and not genres_j:
                dissimilarity = 0.0
            elif not genres_i or not genres_j:
                dissimilarity = 1.0
            else:
                # Jaccard distance = 1 - Jaccard similarity
                intersection = len(genres_i & genres_j)
                union = len(genres_i | genres_j)
                dissimilarity = 1.0 - (intersection / union)
            
            dissimilarities.append(dissimilarity)
    
    avg_dissimilarity = np.mean(dissimilarities)
    return round(avg_dissimilarity, 4)


def calculate_genre_coverage(
    recommendations: list[dict],
) -> int:
    """
    Calculate number of unique genres in recommendation list.
    
    Args:
        recommendations: List of dicts with 'genres' field
    
    Returns:
        Number of unique genres
    """
    all_genres = set()
    
    for rec in recommendations:
        genres = rec.get("genres", [])
        all_genres.update(genres)
    
    return len(all_genres)


def evaluate_recommendations(
    y_true: list[int],
    y_pred: list[float],
    recommendations: list[dict],
) -> dict:
    """
    Compute all validation metrics for a recommendation list.
    
    Args:
        y_true: Binary relevance labels
        y_pred: Predicted scores
        recommendations: List of game dicts with metadata
    
    Returns:
        Dict of metric name -> value
    """
    metrics = {
        "ndcg_10": calculate_ndcg(y_true, y_pred, k=10),
        "ndcg_20": calculate_ndcg(y_true, y_pred, k=20),
        "mrr": calculate_mrr(y_true, y_pred),
        "diversity": calculate_intra_list_diversity(recommendations),
        "genre_coverage": calculate_genre_coverage(recommendations),
    }
    
    return metrics
