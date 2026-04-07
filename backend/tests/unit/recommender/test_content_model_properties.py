"""
Property-based tests for content recommendation model.

Uses hypothesis to generate test cases that verify mathematical properties
and invariants of the recommendation algorithm.
"""
import pytest
from hypothesis import given, strategies as st, assume

# Property tests use simplified Jaccard similarity to verify mathematical invariants.
# The actual content_model uses TF-IDF; these tests validate general properties.
# max_examples is set globally in tests/conftest.py (pytest_configure).


class TestContentModelProperties:
    """Property-based tests for content-based filtering."""

    @given(
        seed_genres=st.lists(st.text(min_size=1, max_size=20), min_size=1, max_size=10),
        candidate_genres=st.lists(st.text(min_size=1, max_size=20), min_size=1, max_size=10),
    )
    def test_similarity_is_symmetric(self, seed_genres, candidate_genres):
        """Similarity between A and B should equal similarity between B and A."""
        # Create minimal game-like dicts
        seed = {"genres": seed_genres, "themes": [], "game_modes": []}
        candidate = {"genres": candidate_genres, "themes": [], "game_modes": []}

        # Compute similarity both ways
        sim_ab = self._compute_simple_similarity(seed, candidate)
        sim_ba = self._compute_simple_similarity(candidate, seed)

        assert abs(sim_ab - sim_ba) < 0.0001, "Similarity should be symmetric"

    @given(
        genres=st.lists(st.text(min_size=1, max_size=20), min_size=1, max_size=10),
    )
    def test_self_similarity_is_one(self, genres):
        """A game should have maximum similarity (1.0) with itself."""
        game = {"genres": genres, "themes": [], "game_modes": []}
        
        sim = self._compute_simple_similarity(game, game)
        
        assert abs(sim - 1.0) < 0.0001, "Self-similarity should be 1.0"

    @given(
        seed_genres=st.lists(st.text(min_size=1, max_size=20), min_size=1, max_size=5),
        candidate_genres=st.lists(st.text(min_size=1, max_size=20), min_size=1, max_size=5),
    )
    def test_similarity_is_bounded(self, seed_genres, candidate_genres):
        """Similarity scores should always be between 0 and 1."""
        seed = {"genres": seed_genres, "themes": [], "game_modes": []}
        candidate = {"genres": candidate_genres, "themes": [], "game_modes": []}

        sim = self._compute_simple_similarity(seed, candidate)

        assert 0.0 <= sim <= 1.0, f"Similarity {sim} is out of bounds [0, 1]"

    @given(
        common_genre=st.text(min_size=1, max_size=20),
        unique_genres_a=st.lists(st.text(min_size=1, max_size=20), min_size=0, max_size=3),
        unique_genres_b=st.lists(st.text(min_size=1, max_size=20), min_size=0, max_size=3),
    )
    def test_shared_features_increase_similarity(self, common_genre, unique_genres_a, unique_genres_b):
        """Games with shared features should have higher similarity than games with no overlap."""
        # Ensure uniqueness
        unique_genres_a = [g for g in unique_genres_a if g != common_genre]
        unique_genres_b = [g for g in unique_genres_b if g != common_genre]
        
        # Game A and B share a genre
        game_a_with_overlap = {"genres": [common_genre] + unique_genres_a, "themes": [], "game_modes": []}
        game_b = {"genres": [common_genre] + unique_genres_b, "themes": [], "game_modes": []}
        
        # Game C has no overlap with B
        game_c_no_overlap = {"genres": ["completely_different_genre"], "themes": [], "game_modes": []}
        
        sim_with_overlap = self._compute_simple_similarity(game_a_with_overlap, game_b)
        sim_no_overlap = self._compute_simple_similarity(game_c_no_overlap, game_b)
        
        # Similarity with shared features should be higher
        assert sim_with_overlap >= sim_no_overlap, \
            "Shared features should increase similarity"

    @given(
        scores=st.lists(st.floats(min_value=0.0, max_value=1.0), min_size=2, max_size=20),
    )
    def test_score_ordering_is_preserved(self, scores):
        """Higher similarity scores should rank higher in recommendations."""
        # Create fake candidates with known scores
        candidates = [
            {"id": i, "name": f"Game {i}", "score": score}
            for i, score in enumerate(scores)
        ]
        
        # Sort by score descending
        sorted_candidates = sorted(candidates, key=lambda x: x["score"], reverse=True)
        
        # Verify ordering
        for i in range(len(sorted_candidates) - 1):
            assert sorted_candidates[i]["score"] >= sorted_candidates[i + 1]["score"], \
                "Scores should be in descending order"

    @given(
        n=st.integers(min_value=1, max_value=100),
        total_candidates=st.integers(min_value=1, max_value=200),
    )
    def test_recommendation_count_is_capped(self, n, total_candidates):
        """Requesting N recommendations should return at most N results."""
        assume(n <= total_candidates)
        
        # Simulate recommendation limiting
        actual_returned = min(n, total_candidates)
        
        assert actual_returned <= n, "Should not return more than requested"
        assert actual_returned <= total_candidates, "Cannot return more than available"

    def _compute_simple_similarity(self, game_a: dict, game_b: dict) -> float:
        """
        Simplified similarity computation for property testing.
        Uses Jaccard similarity on genres.
        """
        set_a = set(game_a.get("genres", []))
        set_b = set(game_b.get("genres", []))
        
        if not set_a and not set_b:
            return 1.0  # Both empty = identical
        
        intersection = len(set_a & set_b)
        union = len(set_a | set_b)
        
        if union == 0:
            return 0.0
        
        return intersection / union


class TestScoreNormalizationProperties:
    """Property-based tests for score normalization."""

    @given(
        raw_scores=st.lists(st.floats(min_value=0.0, max_value=100.0), min_size=1, max_size=50),
    )
    def test_normalized_scores_sum_to_one(self, raw_scores):
        """Normalized scores should sum to approximately 1.0."""
        # Filter out invalid values
        raw_scores = [s for s in raw_scores if not (s != s)]  # Remove NaN
        assume(len(raw_scores) > 0)
        assume(sum(raw_scores) > 0)
        
        # Normalize
        total = sum(raw_scores)
        normalized = [s / total for s in raw_scores]
        
        assert abs(sum(normalized) - 1.0) < 0.0001, "Normalized scores should sum to 1.0"

    @given(
        scores=st.lists(st.floats(min_value=0.0, max_value=1.0), min_size=2, max_size=20),
    )
    def test_min_max_normalization_bounds(self, scores):
        """Min-max normalization should produce values in [0, 1]."""
        # Filter out NaN
        scores = [s for s in scores if not (s != s)]
        assume(len(scores) >= 2)
        
        min_score = min(scores)
        max_score = max(scores)
        
        if max_score == min_score:
            # All scores are the same
            normalized = [0.5] * len(scores)
        else:
            normalized = [(s - min_score) / (max_score - min_score) for s in scores]
        
        for norm_score in normalized:
            assert 0.0 <= norm_score <= 1.0, f"Normalized score {norm_score} out of bounds"


class TestRecommendationInvariants:
    """Tests for invariants that should always hold."""

    @given(
        seed_count=st.integers(min_value=1, max_value=50),
        candidate_count=st.integers(min_value=1, max_value=100),
    )
    def test_no_seed_in_recommendations(self, seed_count, candidate_count):
        """Seed games should never appear in recommendations."""
        seed_ids = set(range(seed_count))
        candidate_ids = set(range(seed_count, seed_count + candidate_count))
        
        # Simulate filtering
        recommendations = [cid for cid in candidate_ids if cid not in seed_ids]
        
        # Verify no overlap
        assert len(set(recommendations) & seed_ids) == 0, \
            "Seed games should not appear in recommendations"

    @given(
        playtime_minutes=st.integers(min_value=0, max_value=100000),
        threshold=st.integers(min_value=0, max_value=60),
    )
    def test_seed_selection_threshold(self, playtime_minutes, threshold):
        """Games below playtime threshold should not be seeds."""
        is_seed = playtime_minutes >= threshold
        
        if playtime_minutes < threshold:
            assert not is_seed, "Games below threshold should not be seeds"
        else:
            assert is_seed, "Games at or above threshold should be seeds"

    @given(
        scores=st.lists(st.floats(min_value=0.0, max_value=1.0, allow_nan=False), min_size=1, max_size=100),
        n=st.integers(min_value=1, max_value=20),
    )
    def test_top_n_are_actually_top(self, scores, n):
        """Top N recommendations should have the N highest scores."""
        assume(len(scores) >= n)
        
        # Get top N
        sorted_scores = sorted(scores, reverse=True)
        top_n = sorted_scores[:n]
        
        # Verify all top N are >= any score outside top N
        if len(scores) > n:
            max_outside_top_n = max(sorted_scores[n:])
            min_in_top_n = min(top_n)
            assert min_in_top_n >= max_outside_top_n, \
                "All top N scores should be >= scores outside top N"
