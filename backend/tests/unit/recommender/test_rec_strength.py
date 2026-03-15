"""
Unit tests for recommendation strength scoring.
"""

import pytest
from recommender.rec_strength import (
    calculate_strength_score,
    format_strength_factors,
    StrengthFactors,
)


def test_calculate_strength_score_with_all_signals():
    """Test strength calculation with all signals present."""
    strength_score, factors = calculate_strength_score(
        learned_score=0.8,
        content_score=0.7,
        questionnaire_match=0.6,
        igdb_rating=85.0,
        popularity_score=0.9,
        sentiment_score=0.6,
        hltb_main=15.0,
        user_avg_playtime=12.0,
    )
    
    # Should be high strength due to strong signals
    assert 70.0 <= strength_score <= 100.0
    
    # Check core signals
    assert factors.learned_score == 0.8
    assert factors.content_similarity == 0.7
    assert factors.questionnaire_match == 0.6
    
    # Check boosts
    assert factors.igdb_rating_boost > 0  # High rating
    assert factors.popularity_boost > 0  # Popular
    assert factors.sentiment_boost > 0  # Positive reviews
    assert factors.hltb_fit_boost > 0  # Good length fit (15h vs 12h avg)


def test_calculate_strength_score_learned_ranker_only():
    """Test strength calculation with only learned ranker score."""
    strength_score, factors = calculate_strength_score(
        learned_score=0.75,
        content_score=0.0,
        questionnaire_match=None,
        igdb_rating=None,
        popularity_score=None,
        sentiment_score=None,
        hltb_main=None,
        user_avg_playtime=None,
    )
    
    # With learned=0.75 (50% weight) and content=0.0 (30% weight), 
    # normalized: 0.75 * (0.5/0.8) + 0.0 * (0.3/0.8) = 0.46875 = 46.875%
    assert 45.0 <= strength_score <= 50.0
    
    assert factors.learned_score == 0.75
    assert factors.content_similarity == 0.0
    assert factors.questionnaire_match is None


def test_calculate_strength_score_content_only():
    """Test strength calculation with only content score (TF-IDF fallback)."""
    strength_score, factors = calculate_strength_score(
        learned_score=None,
        content_score=0.65,
        questionnaire_match=None,
        igdb_rating=None,
        popularity_score=None,
        sentiment_score=None,
        hltb_main=None,
        user_avg_playtime=None,
    )
    
    # Should be ~65 (content score scaled to 100)
    assert 60.0 <= strength_score <= 70.0
    
    assert factors.learned_score is None
    assert factors.content_similarity == 0.65


def test_calculate_strength_score_with_boosts():
    """Test that boosts increase the score."""
    # Base case
    base_score, _ = calculate_strength_score(
        learned_score=0.5,
        content_score=0.5,
        questionnaire_match=None,
        igdb_rating=None,
        popularity_score=None,
        sentiment_score=None,
        hltb_main=None,
        user_avg_playtime=None,
    )
    
    # With boosts
    boosted_score, factors = calculate_strength_score(
        learned_score=0.5,
        content_score=0.5,
        questionnaire_match=None,
        igdb_rating=90.0,  # High rating boost
        popularity_score=0.9,  # Popularity boost
        sentiment_score=0.7,  # Sentiment boost
        hltb_main=10.0,
        user_avg_playtime=10.0,  # Perfect length fit
    )
    
    # Boosted should be significantly higher
    assert boosted_score > base_score + 20
    
    assert factors.igdb_rating_boost == 0.15  # Max boost for 90+ rating
    assert factors.popularity_boost == 0.10
    assert factors.sentiment_boost == 0.15
    assert factors.hltb_fit_boost == 0.10


def test_calculate_strength_score_with_penalties():
    """Test that penalties decrease the score."""
    # Base case
    base_score, _ = calculate_strength_score(
        learned_score=0.7,
        content_score=0.7,
        questionnaire_match=None,
        igdb_rating=None,
        popularity_score=None,
        sentiment_score=None,
        hltb_main=None,
        user_avg_playtime=None,
    )
    
    # With penalties
    penalized_score, factors = calculate_strength_score(
        learned_score=0.7,
        content_score=0.7,
        questionnaire_match=None,
        igdb_rating=35.0,  # Low rating penalty
        popularity_score=0.05,  # Niche penalty
        sentiment_score=-0.4,  # Negative sentiment penalty
        hltb_main=50.0,
        user_avg_playtime=10.0,  # Too long (5x user avg)
    )
    
    # Penalized should be significantly lower
    assert penalized_score < base_score - 20
    
    assert factors.low_rating_penalty == -0.15
    assert factors.niche_penalty == -0.10
    assert factors.negative_sentiment_penalty == -0.15
    assert factors.length_mismatch_penalty == -0.10


def test_calculate_strength_score_clamping():
    """Test that scores are clamped to [0, 100]."""
    # Try to create a super high score
    high_score, _ = calculate_strength_score(
        learned_score=1.0,
        content_score=1.0,
        questionnaire_match=1.0,
        igdb_rating=100.0,
        popularity_score=1.0,
        sentiment_score=1.0,
        hltb_main=10.0,
        user_avg_playtime=10.0,
    )
    assert high_score <= 100.0
    
    # Try to create a super low score
    low_score, _ = calculate_strength_score(
        learned_score=0.0,
        content_score=0.0,
        questionnaire_match=0.0,
        igdb_rating=10.0,
        popularity_score=0.01,
        sentiment_score=-0.9,
        hltb_main=100.0,
        user_avg_playtime=5.0,
    )
    assert low_score >= 0.0


def test_format_strength_factors():
    """Test human-readable factor formatting."""
    factors = StrengthFactors(
        learned_score=0.85,
        content_similarity=0.72,
        questionnaire_match=0.68,
        igdb_rating_boost=0.15,
        popularity_boost=0.10,
        sentiment_boost=0.08,
        hltb_fit_boost=0.05,
        low_rating_penalty=-0.08,
        niche_penalty=-0.10,
        negative_sentiment_penalty=0.0,
        length_mismatch_penalty=0.0,
    )
    
    formatted = format_strength_factors(factors)
    
    # Core signals
    assert "Personalized Match" in formatted
    assert formatted["Personalized Match"] == "85%"
    assert "Genre Similarity" in formatted
    assert formatted["Genre Similarity"] == "72%"
    assert "Preference Match" in formatted
    assert formatted["Preference Match"] == "68%"
    
    # Boosts
    assert "High Rating" in formatted
    assert formatted["High Rating"] == "+15%"
    assert "Popular Title" in formatted
    assert formatted["Popular Title"] == "+10%"
    assert "Positive Reviews" in formatted
    assert formatted["Positive Reviews"] == "+8%"
    assert "Good Length Fit" in formatted
    assert formatted["Good Length Fit"] == "+5%"
    
    # Penalties
    assert "Low Rating" in formatted
    assert formatted["Low Rating"] == "-8%"
    assert "Niche Title" in formatted
    assert formatted["Niche Title"] == "-10%"
    
    # Should not include zero factors
    assert "Mixed Reviews" not in formatted
    assert "Length Mismatch" not in formatted


def test_format_strength_factors_minimal():
    """Test formatting with minimal factors."""
    factors = StrengthFactors(
        learned_score=None,
        content_similarity=0.6,
        questionnaire_match=None,
    )
    
    formatted = format_strength_factors(factors)
    
    assert "Genre Similarity" in formatted
    assert len(formatted) == 1  # Only content similarity present


def test_igdb_rating_boost_tiers():
    """Test IGDB rating boost tiers."""
    # 80+ rating
    _, factors_high = calculate_strength_score(
        learned_score=0.5, content_score=0.5, questionnaire_match=None,
        igdb_rating=85.0, popularity_score=None, sentiment_score=None,
        hltb_main=None, user_avg_playtime=None,
    )
    assert factors_high.igdb_rating_boost == 0.15
    
    # 70-79 rating
    _, factors_mid = calculate_strength_score(
        learned_score=0.5, content_score=0.5, questionnaire_match=None,
        igdb_rating=75.0, popularity_score=None, sentiment_score=None,
        hltb_main=None, user_avg_playtime=None,
    )
    assert factors_mid.igdb_rating_boost == 0.10
    
    # 60-69 rating
    _, factors_low = calculate_strength_score(
        learned_score=0.5, content_score=0.5, questionnaire_match=None,
        igdb_rating=65.0, popularity_score=None, sentiment_score=None,
        hltb_main=None, user_avg_playtime=None,
    )
    assert factors_low.igdb_rating_boost == 0.05
    
    # <60 rating
    _, factors_none = calculate_strength_score(
        learned_score=0.5, content_score=0.5, questionnaire_match=None,
        igdb_rating=55.0, popularity_score=None, sentiment_score=None,
        hltb_main=None, user_avg_playtime=None,
    )
    assert factors_none.igdb_rating_boost == 0.0


def test_length_fit_calculation():
    """Test HLTB length fit boost/penalty logic."""
    # Perfect fit (exact match)
    _, factors_perfect = calculate_strength_score(
        learned_score=0.5, content_score=0.5, questionnaire_match=None,
        igdb_rating=None, popularity_score=None, sentiment_score=None,
        hltb_main=10.0, user_avg_playtime=10.0,
    )
    assert factors_perfect.hltb_fit_boost == 0.10
    assert factors_perfect.length_mismatch_penalty == 0.0
    
    # Good fit (within ±30%)
    _, factors_good = calculate_strength_score(
        learned_score=0.5, content_score=0.5, questionnaire_match=None,
        igdb_rating=None, popularity_score=None, sentiment_score=None,
        hltb_main=12.0, user_avg_playtime=10.0,
    )
    assert factors_good.hltb_fit_boost == 0.10
    assert factors_good.length_mismatch_penalty == 0.0
    
    # Moderate mismatch (within ±50%)
    _, factors_moderate = calculate_strength_score(
        learned_score=0.5, content_score=0.5, questionnaire_match=None,
        igdb_rating=None, popularity_score=None, sentiment_score=None,
        hltb_main=14.0, user_avg_playtime=10.0,
    )
    assert factors_moderate.hltb_fit_boost == 0.05
    assert factors_moderate.length_mismatch_penalty == 0.0
    
    # Large mismatch (2x or more)
    _, factors_mismatch = calculate_strength_score(
        learned_score=0.5, content_score=0.5, questionnaire_match=None,
        igdb_rating=None, popularity_score=None, sentiment_score=None,
        hltb_main=25.0, user_avg_playtime=10.0,
    )
    assert factors_mismatch.hltb_fit_boost == 0.0
    assert factors_mismatch.length_mismatch_penalty == -0.10
