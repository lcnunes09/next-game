"""
Unit tests for recommendation strength scoring.

Strength is a deliberately pure quality/preference-fit signal, separate
from "Taste fit" (rec.score, the score that actually ranked the list) —
see rec_strength.py's own module docstring and the frontend tooltip
copy in RecommendationCard.tsx/DiscoverCard.tsx for why learned_score,
content_score, and popularity_score are not inputs here.
"""

import pytest
from recommender.rec_strength import (
    calculate_strength_score,
    format_strength_factors,
    StrengthFactors,
)


def test_no_signals_at_all_is_the_neutral_midpoint():
    strength_score, factors = calculate_strength_score(
        igdb_rating=None,
        sentiment_score=None,
        hltb_main=None,
        user_avg_playtime=None,
        questionnaire_match=None,
    )
    assert strength_score == 50.0
    assert factors.questionnaire_match is None


def test_questionnaire_match_alone_sets_the_base_score():
    strength_score, factors = calculate_strength_score(
        igdb_rating=None,
        sentiment_score=None,
        hltb_main=None,
        user_avg_playtime=None,
        questionnaire_match=0.8,
    )
    assert strength_score == 80.0
    assert factors.questionnaire_match == 0.8


def test_calculate_strength_score_with_all_signals():
    strength_score, factors = calculate_strength_score(
        igdb_rating=85.0,
        sentiment_score=0.6,
        hltb_main=15.0,
        user_avg_playtime=12.0,
        questionnaire_match=0.6,
    )
    # High base (0.6) plus rating/sentiment/length boosts should push this high.
    assert 70.0 <= strength_score <= 100.0
    assert factors.igdb_rating_boost > 0
    assert factors.sentiment_boost > 0
    assert factors.hltb_fit_boost > 0


def test_calculate_strength_score_with_boosts():
    base_score, _ = calculate_strength_score(
        igdb_rating=None, sentiment_score=None, hltb_main=None, user_avg_playtime=None,
    )
    boosted_score, factors = calculate_strength_score(
        igdb_rating=90.0,  # High rating boost
        sentiment_score=0.7,  # Sentiment boost
        hltb_main=10.0,
        user_avg_playtime=10.0,  # Perfect length fit
    )
    assert boosted_score > base_score + 20
    assert factors.igdb_rating_boost == 0.15  # Max boost for 90+ rating
    assert factors.sentiment_boost == 0.15
    assert factors.hltb_fit_boost == 0.10


def test_calculate_strength_score_with_penalties():
    base_score, _ = calculate_strength_score(
        igdb_rating=None, sentiment_score=None, hltb_main=None, user_avg_playtime=None,
    )
    penalized_score, factors = calculate_strength_score(
        igdb_rating=35.0,  # Low rating penalty
        sentiment_score=-0.4,  # Negative sentiment penalty
        hltb_main=50.0,
        user_avg_playtime=10.0,  # Too long (5x user avg)
    )
    assert penalized_score < base_score - 20
    assert factors.low_rating_penalty == -0.15
    assert factors.negative_sentiment_penalty == -0.15
    assert factors.length_mismatch_penalty == -0.10


def test_calculate_strength_score_clamping():
    high_score, _ = calculate_strength_score(
        igdb_rating=100.0, sentiment_score=1.0, hltb_main=10.0, user_avg_playtime=10.0,
        questionnaire_match=1.0,
    )
    assert high_score <= 100.0

    low_score, _ = calculate_strength_score(
        igdb_rating=10.0, sentiment_score=-0.9, hltb_main=100.0, user_avg_playtime=5.0,
        questionnaire_match=0.0,
    )
    assert low_score >= 0.0


def test_popularity_is_not_an_accepted_input():
    """popularity_score was removed entirely — it fights novelty_score
    the same way it does in hybrid.py's quality_prior_score, and a
    caller passing it should get a clear TypeError, not silent ignoring."""
    with pytest.raises(TypeError):
        calculate_strength_score(
            igdb_rating=80.0, sentiment_score=0.5, hltb_main=10.0,
            user_avg_playtime=10.0, popularity_score=0.9,
        )


def test_format_strength_factors():
    factors = StrengthFactors(
        questionnaire_match=0.68,
        igdb_rating_boost=0.15,
        sentiment_boost=0.08,
        hltb_fit_boost=0.05,
        low_rating_penalty=-0.08,
        negative_sentiment_penalty=0.0,
        length_mismatch_penalty=0.0,
    )
    formatted = format_strength_factors(factors)

    assert "Preference Match" in formatted
    assert formatted["Preference Match"] == "68%"

    assert "High Rating" in formatted
    assert formatted["High Rating"] == "+15%"
    assert "Positive Reviews" in formatted
    assert formatted["Positive Reviews"] == "+8%"
    assert "Good Length Fit" in formatted
    assert formatted["Good Length Fit"] == "+5%"

    assert "Low Rating" in formatted
    assert formatted["Low Rating"] == "-8%"

    assert "Mixed Reviews" not in formatted
    assert "Length Mismatch" not in formatted

    # Retired chips must never appear again.
    assert "Personalized Match" not in formatted
    assert "Genre Similarity" not in formatted
    assert "Popular Title" not in formatted
    assert "Niche Title" not in formatted


def test_format_strength_factors_minimal():
    factors = StrengthFactors(questionnaire_match=None, igdb_rating_boost=0.05)
    formatted = format_strength_factors(factors)
    assert formatted == {"High Rating": "+5%"}


def test_format_strength_factors_empty_when_nothing_present():
    formatted = format_strength_factors(StrengthFactors())
    assert formatted == {}


def test_igdb_rating_boost_tiers():
    _, factors_high = calculate_strength_score(igdb_rating=85.0, sentiment_score=None, hltb_main=None, user_avg_playtime=None)
    assert factors_high.igdb_rating_boost == 0.15

    _, factors_mid = calculate_strength_score(igdb_rating=75.0, sentiment_score=None, hltb_main=None, user_avg_playtime=None)
    assert factors_mid.igdb_rating_boost == 0.10

    _, factors_low = calculate_strength_score(igdb_rating=65.0, sentiment_score=None, hltb_main=None, user_avg_playtime=None)
    assert factors_low.igdb_rating_boost == 0.05

    _, factors_none = calculate_strength_score(igdb_rating=55.0, sentiment_score=None, hltb_main=None, user_avg_playtime=None)
    assert factors_none.igdb_rating_boost == 0.0


def test_length_fit_calculation():
    # Perfect fit (exact match)
    _, factors_perfect = calculate_strength_score(igdb_rating=None, sentiment_score=None, hltb_main=10.0, user_avg_playtime=10.0)
    assert factors_perfect.hltb_fit_boost == 0.10
    assert factors_perfect.length_mismatch_penalty == 0.0

    # Good fit (within ±30%)
    _, factors_good = calculate_strength_score(igdb_rating=None, sentiment_score=None, hltb_main=12.0, user_avg_playtime=10.0)
    assert factors_good.hltb_fit_boost == 0.10
    assert factors_good.length_mismatch_penalty == 0.0

    # Moderate mismatch (within ±50%)
    _, factors_moderate = calculate_strength_score(igdb_rating=None, sentiment_score=None, hltb_main=14.0, user_avg_playtime=10.0)
    assert factors_moderate.hltb_fit_boost == 0.05
    assert factors_moderate.length_mismatch_penalty == 0.0

    # Large mismatch (2x or more)
    _, factors_mismatch = calculate_strength_score(igdb_rating=None, sentiment_score=None, hltb_main=25.0, user_avg_playtime=10.0)
    assert factors_mismatch.hltb_fit_boost == 0.0
    assert factors_mismatch.length_mismatch_penalty == -0.10
