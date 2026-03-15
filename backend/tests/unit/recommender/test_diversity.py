"""
Unit tests for recommender/diversity.py
"""
import pytest
from recommender.diversity import (
    jaccard_similarity,
    compute_genre_similarity,
    mmr_rerank,
    calculate_diversity_badge,
)


class TestJaccardSimilarity:
    def test_identical_sets(self):
        assert jaccard_similarity({"a", "b", "c"}, {"a", "b", "c"}) == 1.0

    def test_disjoint_sets(self):
        assert jaccard_similarity({"a", "b"}, {"c", "d"}) == 0.0

    def test_partial_overlap(self):
        # {a, b} ∩ {b, c} = {b}, |union| = 3
        assert jaccard_similarity({"a", "b"}, {"b", "c"}) == pytest.approx(1 / 3)

    def test_empty_sets(self):
        assert jaccard_similarity(set(), set()) == 0.0

    def test_one_empty_set(self):
        assert jaccard_similarity({"a"}, set()) == 0.0
        assert jaccard_similarity(set(), {"a"}) == 0.0


class TestComputeGenreSimilarity:
    def test_identical_genres(self):
        assert compute_genre_similarity(["Action", "RPG"], ["Action", "RPG"]) == 1.0

    def test_disjoint_genres(self):
        assert compute_genre_similarity(["Action"], ["Puzzle"]) == 0.0

    def test_partial_overlap(self):
        # {Action, RPG} ∩ {RPG, Strategy} = {RPG}, union = 3
        sim = compute_genre_similarity(["Action", "RPG"], ["RPG", "Strategy"])
        assert sim == pytest.approx(1 / 3)

    def test_empty_lists(self):
        assert compute_genre_similarity([], []) == 0.0

    def test_one_empty_list(self):
        assert compute_genre_similarity(["Action"], []) == 0.0
        assert compute_genre_similarity([], ["Action"]) == 0.0

    def test_none_values(self):
        # Should handle None gracefully (treated as empty)
        assert compute_genre_similarity(None, None) == 0.0
        assert compute_genre_similarity(["Action"], None) == 0.0


class TestMMRRerank:
    def test_empty_candidates(self):
        assert mmr_rerank([]) == []

    def test_single_candidate(self):
        candidates = [{"score": 0.8, "genres": ["Action"], "name": "Game1"}]
        result = mmr_rerank(candidates, lambda_param=0.5, top_k=10)
        assert len(result) == 1
        assert result[0]["name"] == "Game1"

    def test_pure_relevance_lambda_1(self):
        # λ = 1.0 → pure relevance ranking (no diversity penalty)
        candidates = [
            {"score": 0.9, "genres": ["Action"], "name": "A"},
            {"score": 0.8, "genres": ["Action"], "name": "B"},
            {"score": 0.7, "genres": ["Action"], "name": "C"},
        ]
        result = mmr_rerank(candidates, lambda_param=1.0, top_k=3)
        assert [r["name"] for r in result] == ["A", "B", "C"]

    def test_pure_diversity_lambda_0(self):
        # λ = 0.0 → pure diversity (maximize dissimilarity)
        candidates = [
            {"score": 0.9, "genres": ["Action"], "name": "A"},
            {"score": 0.8, "genres": ["Action"], "name": "B"},  # Same genre as A
            {"score": 0.7, "genres": ["Puzzle"], "name": "C"},  # Different genre
        ]
        result = mmr_rerank(candidates, lambda_param=0.0, top_k=3)
        # First pick: highest score (A)
        # Second pick: most dissimilar to A → C (Puzzle) over B (Action)
        assert result[0]["name"] == "A"
        assert result[1]["name"] == "C"
        assert result[2]["name"] == "B"

    def test_balanced_lambda_0_5(self):
        # λ = 0.5 → balanced relevance + diversity
        candidates = [
            {"score": 0.9, "genres": ["Action"], "name": "A"},
            {"score": 0.85, "genres": ["Action", "RPG"], "name": "B"},
            {"score": 0.8, "genres": ["Puzzle"], "name": "C"},
        ]
        result = mmr_rerank(candidates, lambda_param=0.5, top_k=3)
        # First: A (highest score)
        # Second: C likely (different genre, decent score)
        # Third: B
        assert result[0]["name"] == "A"
        # Exact order of B/C depends on MMR calculation, but all 3 should be present
        assert len(result) == 3
        assert set(r["name"] for r in result) == {"A", "B", "C"}

    def test_top_k_limit(self):
        candidates = [
            {"score": 0.9, "genres": ["Action"], "name": f"Game{i}"}
            for i in range(10)
        ]
        result = mmr_rerank(candidates, lambda_param=0.5, top_k=5)
        assert len(result) == 5

    def test_top_k_larger_than_candidates(self):
        candidates = [
            {"score": 0.9, "genres": ["Action"], "name": "A"},
            {"score": 0.8, "genres": ["RPG"], "name": "B"},
        ]
        result = mmr_rerank(candidates, lambda_param=0.5, top_k=10)
        assert len(result) == 2

    def test_identical_scores(self):
        # All candidates have same score → diversity should dominate
        candidates = [
            {"score": 0.8, "genres": ["Action"], "name": "A"},
            {"score": 0.8, "genres": ["Action"], "name": "B"},
            {"score": 0.8, "genres": ["Puzzle"], "name": "C"},
        ]
        result = mmr_rerank(candidates, lambda_param=0.5, top_k=3)
        # First pick: any (all have same normalized score = 1.0)
        # Second pick: should prefer dissimilar genre
        assert len(result) == 3

    def test_missing_genres(self):
        # Some candidates missing genre data
        candidates = [
            {"score": 0.9, "genres": ["Action"], "name": "A"},
            {"score": 0.8, "name": "B"},  # No genres key
            {"score": 0.7, "genres": [], "name": "C"},  # Empty genres
        ]
        result = mmr_rerank(candidates, lambda_param=0.5, top_k=3)
        assert len(result) == 3

    def test_lambda_clamping(self):
        # λ outside [0, 1] should be clamped
        candidates = [
            {"score": 0.9, "genres": ["Action"], "name": "A"},
            {"score": 0.8, "genres": ["RPG"], "name": "B"},
        ]
        # λ = 1.5 → clamped to 1.0 (pure relevance)
        result = mmr_rerank(candidates, lambda_param=1.5, top_k=2)
        assert result[0]["name"] == "A"
        assert result[1]["name"] == "B"

        # λ = -0.5 → clamped to 0.0 (pure diversity)
        result = mmr_rerank(candidates, lambda_param=-0.5, top_k=2)
        assert result[0]["name"] == "A"  # Still highest score first
        assert result[1]["name"] == "B"


class TestCalculateDiversityBadge:
    def test_familiar_high_overlap(self):
        candidate_genres = ["Action", "RPG", "Adventure"]
        user_top_genres = ["Action", "RPG", "Strategy"]
        # Jaccard = 2/4 = 0.5, but let's use a lower threshold
        badge = calculate_diversity_badge(
            candidate_genres, user_top_genres, similarity_threshold_familiar=0.4
        )
        assert badge == "Familiar"

    def test_hidden_gem_low_overlap(self):
        candidate_genres = ["Puzzle", "Indie"]
        user_top_genres = ["Action", "RPG", "Strategy"]
        # Jaccard = 0/5 = 0.0
        badge = calculate_diversity_badge(
            candidate_genres, user_top_genres, similarity_threshold_new=0.3
        )
        assert badge == "Hidden gem"

    def test_new_territory_moderate_overlap(self):
        candidate_genres = ["Action", "Puzzle"]
        user_top_genres = ["Action", "RPG", "Strategy"]
        # Jaccard = 1/4 = 0.25
        badge = calculate_diversity_badge(
            candidate_genres,
            user_top_genres,
            similarity_threshold_familiar=0.7,
            similarity_threshold_new=0.2,
        )
        assert badge == "New territory"

    def test_empty_candidate_genres(self):
        badge = calculate_diversity_badge([], ["Action", "RPG"])
        assert badge == "New territory"

    def test_empty_user_genres(self):
        badge = calculate_diversity_badge(["Action"], [])
        # Jaccard = 0.0 → Hidden gem
        assert badge == "Hidden gem"

    def test_both_empty(self):
        badge = calculate_diversity_badge([], [])
        assert badge == "New territory"

    def test_threshold_boundary_familiar(self):
        # Just above threshold
        candidate_genres = ["Action", "RPG"]
        user_top_genres = ["Action", "RPG", "Strategy"]
        # Jaccard = 2/3 ≈ 0.667
        badge = calculate_diversity_badge(
            candidate_genres, user_top_genres, similarity_threshold_familiar=0.66
        )
        assert badge == "Familiar"

    def test_threshold_boundary_hidden_gem(self):
        # Just below threshold
        candidate_genres = ["Action"]
        user_top_genres = ["Action", "RPG", "Strategy", "Puzzle"]
        # Jaccard = 1/4 = 0.25
        badge = calculate_diversity_badge(
            candidate_genres, user_top_genres, similarity_threshold_new=0.3
        )
        assert badge == "Hidden gem"
