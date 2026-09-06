"""
Unit tests for recommendation validation metrics (see specs/enhanced-recommendations.md Phase 2).
"""
import pytest
import numpy as np
from datetime import datetime, timezone, timedelta
from recommender.validation import (
    temporal_split,
    calculate_ndcg,
    calculate_mrr,
    calculate_intra_list_diversity,
    calculate_genre_coverage,
    evaluate_recommendations,
)


def test_temporal_split():
    """Should split data by timestamp into train/test sets."""
    interactions = [
        {"game_id": 1, "timestamp": datetime(2024, 1, 1, tzinfo=timezone.utc), "label": 1},
        {"game_id": 2, "timestamp": datetime(2024, 2, 1, tzinfo=timezone.utc), "label": 1},
        {"game_id": 3, "timestamp": datetime(2024, 3, 1, tzinfo=timezone.utc), "label": 0},
        {"game_id": 4, "timestamp": datetime(2024, 4, 1, tzinfo=timezone.utc), "label": 1},
        {"game_id": 5, "timestamp": datetime(2024, 5, 1, tzinfo=timezone.utc), "label": 0},
    ]
    
    train, test = temporal_split(interactions, split_ratio=0.6)
    
    assert len(train) == 3
    assert len(test) == 2
    assert train[-1]["game_id"] == 3
    assert test[0]["game_id"] == 4


def test_temporal_split_empty():
    """Should handle empty interactions."""
    train, test = temporal_split([], split_ratio=0.8)
    
    assert len(train) == 0
    assert len(test) == 0


def test_calculate_ndcg_perfect():
    """Perfect ranking should give nDCG = 1.0."""
    y_true = [1, 1, 0, 0, 0]
    y_pred = [0.9, 0.8, 0.3, 0.2, 0.1]
    
    ndcg = calculate_ndcg(y_true, y_pred, k=5)
    
    assert abs(ndcg - 1.0) < 0.01


def test_calculate_ndcg_worst():
    """Worst ranking should give nDCG close to 0."""
    y_true = [1, 1, 0, 0, 0]
    y_pred = [0.1, 0.2, 0.9, 0.8, 0.7]
    
    ndcg = calculate_ndcg(y_true, y_pred, k=5)
    
    assert ndcg < 0.6


def test_calculate_ndcg_at_k():
    """Should only consider top k items."""
    y_true = [1, 0, 0, 1, 1]
    y_pred = [0.9, 0.8, 0.7, 0.6, 0.5]
    
    ndcg_3 = calculate_ndcg(y_true, y_pred, k=3)
    ndcg_5 = calculate_ndcg(y_true, y_pred, k=5)
    
    # nDCG@3 should be lower because relevant items are at positions 4 and 5
    assert ndcg_3 < ndcg_5


def test_calculate_ndcg_no_relevant():
    """Should return 0 if no relevant items."""
    y_true = [0, 0, 0, 0, 0]
    y_pred = [0.9, 0.8, 0.7, 0.6, 0.5]
    
    ndcg = calculate_ndcg(y_true, y_pred, k=5)
    
    assert ndcg == 0.0


def test_calculate_mrr_first_position():
    """First relevant item at position 1 should give MRR = 1.0."""
    y_true = [1, 0, 0, 0, 0]
    y_pred = [0.9, 0.8, 0.7, 0.6, 0.5]
    
    mrr = calculate_mrr(y_true, y_pred)
    
    assert mrr == 1.0


def test_calculate_mrr_third_position():
    """First relevant item at position 3 should give MRR = 1/3."""
    y_true = [0, 0, 1, 0, 0]
    y_pred = [0.9, 0.8, 0.7, 0.6, 0.5]
    
    mrr = calculate_mrr(y_true, y_pred)
    
    assert abs(mrr - 1/3) < 0.01


def test_calculate_mrr_no_relevant():
    """Should return 0 if no relevant items."""
    y_true = [0, 0, 0, 0, 0]
    y_pred = [0.9, 0.8, 0.7, 0.6, 0.5]
    
    mrr = calculate_mrr(y_true, y_pred)
    
    assert mrr == 0.0


def test_calculate_intra_list_diversity():
    """Should calculate average pairwise dissimilarity."""
    recommendations = [
        {"game_id": 1, "genres": ["Action", "RPG"]},
        {"game_id": 2, "genres": ["Action", "Shooter"]},
        {"game_id": 3, "genres": ["Strategy", "Simulation"]},
    ]
    
    diversity = calculate_intra_list_diversity(recommendations)
    
    # Game 1 and 2 share "Action" (1 overlap)
    # Game 1 and 3 share nothing (0 overlap)
    # Game 2 and 3 share nothing (0 overlap)
    # Average dissimilarity should be high
    assert 0 <= diversity <= 1
    assert diversity > 0.5


def test_calculate_intra_list_diversity_identical():
    """Identical games should give diversity = 0."""
    recommendations = [
        {"game_id": 1, "genres": ["Action", "RPG"]},
        {"game_id": 2, "genres": ["Action", "RPG"]},
        {"game_id": 3, "genres": ["Action", "RPG"]},
    ]
    
    diversity = calculate_intra_list_diversity(recommendations)
    
    assert diversity == 0.0


def test_calculate_intra_list_diversity_single_game():
    """Single game should give diversity = 0."""
    recommendations = [
        {"game_id": 1, "genres": ["Action"]},
    ]
    
    diversity = calculate_intra_list_diversity(recommendations)
    
    assert diversity == 0.0


def test_calculate_genre_coverage():
    """Should count unique genres in recommendations."""
    recommendations = [
        {"game_id": 1, "genres": ["Action", "RPG"]},
        {"game_id": 2, "genres": ["Action", "Shooter"]},
        {"game_id": 3, "genres": ["Strategy"]},
    ]
    
    coverage = calculate_genre_coverage(recommendations)
    
    assert coverage == 4


def test_calculate_genre_coverage_empty():
    """Should return 0 for empty recommendations."""
    coverage = calculate_genre_coverage([])
    
    assert coverage == 0


def test_evaluate_recommendations():
    """Should compute all metrics for a recommendation list."""
    y_true = [1, 1, 0, 0, 0]
    y_pred = [0.9, 0.8, 0.3, 0.2, 0.1]
    recommendations = [
        {"game_id": 1, "genres": ["Action", "RPG"]},
        {"game_id": 2, "genres": ["Action", "Shooter"]},
        {"game_id": 3, "genres": ["Strategy"]},
        {"game_id": 4, "genres": ["Sports"]},
        {"game_id": 5, "genres": ["Racing"]},
    ]
    
    metrics = evaluate_recommendations(y_true, y_pred, recommendations)
    
    assert "ndcg_10" in metrics
    assert "ndcg_20" in metrics
    assert "mrr" in metrics
    assert "diversity" in metrics
    assert "genre_coverage" in metrics
    assert metrics["ndcg_10"] > 0.8
    assert metrics["mrr"] == 1.0
    assert metrics["genre_coverage"] == 6
