"""
Unit tests for feedback-based feature engineering (Phase 0A-v2).
"""
import pytest
from recommender.features import (
    extract_feedback_genre_preferences,
    calculate_feedback_genre_overlap,
)


def test_extract_feedback_genre_preferences_likes_only():
    feedback_games = [
        {"genres": ["RPG", "Adventure"], "feedback_type": "like"},
        {"genres": ["RPG", "Strategy"], "feedback_type": "like"},
    ]
    
    prefs = extract_feedback_genre_preferences(feedback_games)
    
    assert prefs["RPG"] == 1.0  # 2 likes / 2 = 1.0
    assert prefs["Adventure"] == 1.0  # 1 like / 1 = 1.0
    assert prefs["Strategy"] == 1.0  # 1 like / 1 = 1.0


def test_extract_feedback_genre_preferences_dislikes_only():
    feedback_games = [
        {"genres": ["Horror", "Survival"], "feedback_type": "dislike"},
        {"genres": ["Horror", "Action"], "feedback_type": "dislike"},
    ]
    
    prefs = extract_feedback_genre_preferences(feedback_games)
    
    assert prefs["Horror"] == -1.0  # 2 dislikes / 2 = -1.0
    assert prefs["Survival"] == -1.0
    assert prefs["Action"] == -1.0


def test_extract_feedback_genre_preferences_mixed():
    feedback_games = [
        {"genres": ["RPG"], "feedback_type": "like"},
        {"genres": ["RPG"], "feedback_type": "dislike"},
        {"genres": ["RPG"], "feedback_type": "like"},
    ]
    
    prefs = extract_feedback_genre_preferences(feedback_games)
    
    # (1 + (-1) + 1) / 3 = 0.333...
    assert 0.3 <= prefs["RPG"] <= 0.4


def test_extract_feedback_genre_preferences_empty():
    prefs = extract_feedback_genre_preferences([])
    assert prefs == {}


def test_extract_feedback_genre_preferences_ignores_dismiss():
    """Dismissing a recommendation (e.g. a duplicate/wrong edition of an
    already-owned game) must not count as a genre dislike — it carries no
    taste signal, unlike an explicit thumbs-down."""
    feedback_games = [
        {"genres": ["RPG", "Action"], "feedback_type": "dismiss"},
        {"genres": ["RPG"], "feedback_type": "like"},
    ]

    prefs = extract_feedback_genre_preferences(feedback_games)

    assert prefs == {"RPG": 1.0}
    assert "Action" not in prefs


def test_calculate_feedback_genre_overlap_all_liked():
    feedback_prefs = {"RPG": 1.0, "Adventure": 1.0}
    candidate_genres = ["RPG", "Adventure"]
    
    liked_overlap, disliked_overlap = calculate_feedback_genre_overlap(feedback_prefs, candidate_genres)
    
    assert liked_overlap == 1.0  # Perfect match
    assert disliked_overlap == 0.0


def test_calculate_feedback_genre_overlap_all_disliked():
    feedback_prefs = {"Horror": -1.0, "Survival": -1.0}
    candidate_genres = ["Horror", "Survival"]
    
    liked_overlap, disliked_overlap = calculate_feedback_genre_overlap(feedback_prefs, candidate_genres)
    
    assert liked_overlap == 0.0
    assert disliked_overlap == 1.0  # Perfect match with disliked


def test_calculate_feedback_genre_overlap_partial():
    feedback_prefs = {"RPG": 1.0, "Adventure": 1.0, "Strategy": 1.0}
    candidate_genres = ["RPG", "Shooter"]
    
    liked_overlap, disliked_overlap = calculate_feedback_genre_overlap(feedback_prefs, candidate_genres)
    
    # Jaccard: intersection=1 (RPG), union=4 (RPG, Adventure, Strategy, Shooter)
    assert liked_overlap == 0.25
    assert disliked_overlap == 0.0


def test_calculate_feedback_genre_overlap_no_feedback():
    liked_overlap, disliked_overlap = calculate_feedback_genre_overlap({}, ["RPG"])
    assert liked_overlap == 0.0
    assert disliked_overlap == 0.0


def test_calculate_feedback_genre_overlap_no_candidate_genres():
    feedback_prefs = {"RPG": 1.0}
    liked_overlap, disliked_overlap = calculate_feedback_genre_overlap(feedback_prefs, [])
    assert liked_overlap == 0.0
    assert disliked_overlap == 0.0
