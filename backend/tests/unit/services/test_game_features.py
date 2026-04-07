"""
Unit tests for game feature extraction service (Phase 0A).
"""

import pytest
from services.game_features import (
    calculate_popularity_score,
    calculate_sentiment_score,
)


class TestPopularityScore:
    """Test popularity score calculation."""

    def test_none_review_count_returns_none(self):
        assert calculate_popularity_score(None) is None

    def test_zero_review_count_returns_none(self):
        assert calculate_popularity_score(0) is None

    def test_negative_review_count_returns_none(self):
        assert calculate_popularity_score(-10) is None

    def test_small_review_count(self):
        score = calculate_popularity_score(100)
        assert score is not None
        assert 0.0 <= score <= 1.0
        assert score < 0.4

    def test_medium_review_count(self):
        score = calculate_popularity_score(10_000)
        assert score is not None
        assert 0.0 <= score <= 1.0
        assert 0.3 < score < 0.8

    def test_large_review_count(self):
        score = calculate_popularity_score(500_000)
        assert score is not None
        assert score == 1.0

    def test_very_large_review_count_capped_at_one(self):
        score = calculate_popularity_score(1_000_000)
        assert score == 1.0


class TestSentimentScore:
    """Test review sentiment score calculation."""

    def test_none_reviews_returns_none(self):
        assert calculate_sentiment_score(None, 100) is None
        assert calculate_sentiment_score(100, None) is None
        assert calculate_sentiment_score(None, None) is None

    def test_zero_total_reviews_returns_none(self):
        assert calculate_sentiment_score(0, 0) is None

    def test_all_positive(self):
        score = calculate_sentiment_score(100, 0)
        assert score == 1.0

    def test_all_negative(self):
        score = calculate_sentiment_score(0, 100)
        assert score == -1.0

    def test_balanced_reviews(self):
        score = calculate_sentiment_score(50, 50)
        assert score == 0.0

    def test_mostly_positive(self):
        score = calculate_sentiment_score(90, 10)
        assert score == pytest.approx(0.80, abs=0.01)

    def test_mostly_negative(self):
        score = calculate_sentiment_score(30, 70)
        assert score == pytest.approx(-0.40, abs=0.01)

    def test_score_range(self):
        score = calculate_sentiment_score(75, 25)
        assert -1.0 <= score <= 1.0
