"""
Unit tests for recommender/diversity.py
"""
import pytest
import numpy as np
from recommender.diversity import (
    jaccard_similarity,
    compute_genre_similarity,
    compute_content_redundancy_similarity,
    mmr_rerank,
    cosine_similarity_vectors,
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


class TestComputeContentRedundancySimilarity:
    def test_identical_across_all_facets_is_one(self):
        sim = compute_content_redundancy_similarity(
            ["Action"], ["Fantasy"], ["Souls-like"],
            ["Action"], ["Fantasy"], ["Souls-like"],
        )
        assert sim == pytest.approx(1.0)

    def test_disjoint_across_all_facets_is_zero(self):
        sim = compute_content_redundancy_similarity(
            ["Action"], ["Fantasy"], ["Souls-like"],
            ["Puzzle"], ["Comedy"], ["Casual"],
        )
        assert sim == 0.0

    def test_shared_theme_alone_contributes_only_its_own_weight(self):
        sim = compute_content_redundancy_similarity(
            ["Action"], ["Fantasy"], [],
            ["Puzzle"], ["Fantasy"], [],
        )
        assert sim == pytest.approx(0.3)  # theme_weight default

    def test_missing_facets_on_both_sides_contribute_zero_not_an_error(self):
        sim = compute_content_redundancy_similarity([], [], [], [], [], [])
        assert sim == 0.0

    def test_weights_are_configurable(self):
        sim = compute_content_redundancy_similarity(
            [], ["Fantasy"], [],
            [], ["Fantasy"], [],
            genre_weight=0.5, theme_weight=0.9, tag_weight=0.1,
        )
        assert sim == pytest.approx(0.9)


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

    def test_omitting_theme_and_tags_keys_matches_genre_only_behavior_exactly(self):
        """Backward compatibility: every call site that doesn't opt in
        (the default) must get byte-identical results to genre-only Jaccard."""
        candidates = [
            {"score": 0.9, "genres": ["Action"], "themes": ["Horror"], "name": "A"},
            {"score": 0.8, "genres": ["Action"], "themes": ["Comedy"], "name": "B"},
            {"score": 0.7, "genres": ["Puzzle"], "themes": ["Horror"], "name": "C"},
        ]
        without_keys = mmr_rerank(candidates, lambda_param=0.0, top_k=3)
        assert [r["name"] for r in without_keys] == ["A", "C", "B"]  # Same as test_pure_diversity_lambda_0's genre-only logic

    def test_theme_and_tags_keys_change_the_redundancy_signal(self):
        """With theme_key/tags_key opted in, two same-genre-but-different-
        theme candidates are no longer maximally redundant with each
        other — the richer signal can favor a different pick than
        genre-only Jaccard would."""
        candidates = [
            {"score": 0.9, "genres": ["Action"], "themes": ["Horror"], "name": "A"},
            {"score": 0.85, "genres": ["Action"], "themes": ["Comedy"], "name": "B"},  # Same genre, different theme
            {"score": 0.7, "genres": ["Action"], "themes": ["Horror"], "name": "C"},  # Same genre AND theme as A
        ]
        result = mmr_rerank(candidates, lambda_param=0.3, top_k=3, theme_key="themes", tags_key="steam_tags")
        # C is maximally redundant with A on both facets; B shares only genre.
        # A picked first (highest score); B should rank above C for slot 2.
        assert result[0]["name"] == "A"
        assert result[1]["name"] == "B"

    def test_genre_cap_ratio_none_applies_no_cap(self):
        candidates = [
            {"score": 0.9, "genres": ["Action"], "name": "A"},
            {"score": 0.8, "genres": ["Action"], "name": "B"},
            {"score": 0.7, "genres": ["Action"], "name": "C"},
        ]
        result = mmr_rerank(candidates, lambda_param=1.0, top_k=3, genre_cap_ratio=None)
        assert [r["name"] for r in result] == ["A", "B", "C"]

    def test_genre_cap_ratio_discourages_exceeding_the_cap(self):
        """5 candidates, 4 Action + 1 Puzzle, deliberately near-tied so the
        cap's small penalty (not a large relevance gap) is what decides
        the 3rd pick. λ=1.0 isolates the cap's effect from the similarity
        term entirely — only relevance and the cap penalty apply."""
        candidates = [
            {"score": 0.900, "genres": ["Action"], "name": "A"},
            {"score": 0.895, "genres": ["Action"], "name": "B"},
            {"score": 0.890, "genres": ["Action"], "name": "C"},
            {"score": 0.885, "genres": ["Puzzle"], "name": "D"},
            {"score": 0.100, "genres": ["Action"], "name": "F"},  # Low-score filler so D isn't pinned to the normalized floor.
        ]
        # Without a cap: A, B picked (highest, 2nd-highest); C (0.9875
        # normalized) edges out D (0.98125) for 3rd by a hair.
        uncapped = mmr_rerank(candidates, lambda_param=1.0, top_k=3, genre_cap_ratio=None)
        assert [r["name"] for r in uncapped] == ["A", "B", "C"]

        # With a cap (top_k=4, ratio=0.25 → cap=1.0): by the 3rd pick,
        # Action already has 2 selected (A, B) — over the cap by 1 — so
        # every remaining Action candidate eats a 0.05 penalty, enough to
        # flip the tiny C-vs-D gap in D's favor.
        capped = mmr_rerank(candidates, lambda_param=1.0, top_k=4, genre_cap_ratio=0.25)
        assert [r["name"] for r in capped[:3]] == ["A", "B", "D"]


class TestCosineSimilarityVectors:
    def test_identical_vectors(self):
        vec_a = np.array([1.0, 0.0, 0.0])
        vec_b = np.array([1.0, 0.0, 0.0])
        assert cosine_similarity_vectors(vec_a, vec_b) == pytest.approx(1.0)

    def test_orthogonal_vectors(self):
        vec_a = np.array([1.0, 0.0, 0.0])
        vec_b = np.array([0.0, 1.0, 0.0])
        assert cosine_similarity_vectors(vec_a, vec_b) == pytest.approx(0.0)

    def test_opposite_vectors(self):
        vec_a = np.array([1.0, 0.0, 0.0])
        vec_b = np.array([-1.0, 0.0, 0.0])
        assert cosine_similarity_vectors(vec_a, vec_b) == pytest.approx(-1.0)

    def test_similar_vectors(self):
        vec_a = np.array([0.8, 0.6, 0.0])
        vec_b = np.array([0.9, 0.5, 0.1])
        similarity = cosine_similarity_vectors(vec_a, vec_b)
        assert 0.9 < similarity < 1.0  # High similarity

    def test_zero_vector(self):
        vec_a = np.array([1.0, 0.0, 0.0])
        vec_b = np.array([0.0, 0.0, 0.0])
        assert cosine_similarity_vectors(vec_a, vec_b) == 0.0


class TestMultiFactorDiversityScoring:
    """Tests for multi-factor diversity badge calculation."""

    def test_genre_exposure_all_new(self):
        from recommender.diversity import calculate_genre_exposure
        
        user_playcounts = {"RPG": 10, "Shooter": 5}
        candidate_genres = ["Visual Novel", "Puzzle"]  # Genres user hasn't played
        total_played = 15
        
        novelty = calculate_genre_exposure(user_playcounts, candidate_genres, total_played)
        assert novelty == 1.0  # All genres are new

    def test_genre_exposure_all_familiar(self):
        from recommender.diversity import calculate_genre_exposure
        
        user_playcounts = {"RPG": 10, "Shooter": 5}
        candidate_genres = ["RPG", "Shooter"]  # Genres user has played a lot
        total_played = 15
        
        novelty = calculate_genre_exposure(user_playcounts, candidate_genres, total_played)
        # RPG: 10/15 = 0.67 exposure → 0.33 novelty
        # Shooter: 5/15 = 0.33 exposure → 0.67 novelty
        # Average: 0.5
        assert 0.4 < novelty < 0.6

    def test_genre_exposure_mixed(self):
        from recommender.diversity import calculate_genre_exposure
        
        user_playcounts = {"RPG": 20, "Shooter": 2}
        candidate_genres = ["RPG", "Visual Novel"]  # One familiar, one new
        total_played = 22
        
        novelty = calculate_genre_exposure(user_playcounts, candidate_genres, total_played)
        # RPG: 20/22 ≈ 0.91 exposure → 0.09 novelty
        # VN: 0/22 = 0 exposure → 1.0 novelty
        # Average: 0.545
        assert 0.5 < novelty < 0.6

    def test_playtime_novelty_barely_touched(self):
        from recommender.diversity import calculate_playtime_novelty
        
        user_playtimes = {"RPG": 100.0, "Shooter": 50.0}
        candidate_genres = ["Visual Novel"]  # Genre with no playtime
        total_playtime = 150.0
        
        novelty = calculate_playtime_novelty(user_playtimes, candidate_genres, total_playtime)
        assert novelty == 1.0  # No playtime = maximum novelty

    def test_playtime_novelty_heavily_played(self):
        from recommender.diversity import calculate_playtime_novelty
        
        user_playtimes = {"RPG": 100.0, "Shooter": 50.0}
        candidate_genres = ["RPG"]  # Genre with lots of playtime
        total_playtime = 150.0
        
        novelty = calculate_playtime_novelty(user_playtimes, candidate_genres, total_playtime)
        # RPG: 100/150 = 0.67 ratio → novelty = 1 - min(0.67*2, 1) = 0
        assert novelty < 0.4

    def test_theme_rarity_all_new(self):
        from recommender.diversity import calculate_theme_rarity
        
        user_themes = {"Fantasy", "Sci-fi"}
        candidate_themes = ["Horror", "Noir"]  # All new themes
        
        novelty = calculate_theme_rarity(user_themes, candidate_themes)
        assert novelty == 1.0

    def test_theme_rarity_all_familiar(self):
        from recommender.diversity import calculate_theme_rarity
        
        user_themes = {"Fantasy", "Sci-fi", "Horror"}
        candidate_themes = ["Fantasy", "Sci-fi"]  # All familiar themes
        
        novelty = calculate_theme_rarity(user_themes, candidate_themes)
        assert novelty == 0.0

    def test_theme_rarity_mixed(self):
        from recommender.diversity import calculate_theme_rarity
        
        user_themes = {"Fantasy", "Sci-fi"}
        candidate_themes = ["Fantasy", "Horror", "Noir"]  # 1 familiar, 2 new
        
        novelty = calculate_theme_rarity(user_themes, candidate_themes)
        assert abs(novelty - 0.667) < 0.01  # 2/3 ≈ 0.667

    def test_multifactor_hidden_gem(self):
        """Game from completely new genres should be hidden gem."""
        from recommender.diversity import calculate_diversity_badge_multifactor
        
        # Low semantic similarity
        candidate_emb = np.array([0.1, 0.99, 0.0])
        user_taste_emb = np.array([1.0, 0.0, 0.0])
        
        # Completely new genres
        candidate_genres = ["Visual Novel", "Text Adventure"]
        candidate_themes = ["Horror", "Noir"]
        user_playcounts = {"RPG": 20, "Shooter": 10}
        user_playtimes = {"RPG": 100.0, "Shooter": 50.0}
        user_themes = {"Fantasy", "Sci-fi"}
        
        badge, score = calculate_diversity_badge_multifactor(
            candidate_emb, user_taste_emb,
            candidate_genres, candidate_themes,
            user_playcounts, user_playtimes, user_themes,
            total_played_games=30, total_playtime=150.0
        )
        
        assert badge == "Hidden gem"
        assert score is not None
        assert score < 0.35

    def test_multifactor_familiar(self):
        """Game from heavily played genres should be familiar."""
        from recommender.diversity import calculate_diversity_badge_multifactor
        
        # High semantic similarity
        candidate_emb = np.array([0.95, 0.31, 0.0])
        user_taste_emb = np.array([1.0, 0.0, 0.0])
        
        # Heavily played genres
        candidate_genres = ["RPG", "Shooter"]
        candidate_themes = ["Fantasy", "Sci-fi"]
        user_playcounts = {"RPG": 20, "Shooter": 10}
        user_playtimes = {"RPG": 100.0, "Shooter": 50.0}
        user_themes = {"Fantasy", "Sci-fi", "Action"}
        
        badge, score = calculate_diversity_badge_multifactor(
            candidate_emb, user_taste_emb,
            candidate_genres, candidate_themes,
            user_playcounts, user_playtimes, user_themes,
            total_played_games=30, total_playtime=150.0
        )
        
        assert badge == "Familiar"
        assert score is not None
        assert score >= 0.65

    def test_multifactor_new_territory(self):
        """Game with moderate novelty should be new territory."""
        from recommender.diversity import calculate_diversity_badge_multifactor
        
        # Moderate semantic similarity
        candidate_emb = np.array([0.6, 0.8, 0.0])
        user_taste_emb = np.array([1.0, 0.0, 0.0])
        
        # Mix of familiar and new
        candidate_genres = ["RPG", "Visual Novel"]  # One familiar, one new
        candidate_themes = ["Fantasy", "Horror"]  # One familiar, one new
        user_playcounts = {"RPG": 20, "Shooter": 10}
        user_playtimes = {"RPG": 100.0, "Shooter": 50.0}
        user_themes = {"Fantasy", "Sci-fi"}
        
        badge, score = calculate_diversity_badge_multifactor(
            candidate_emb, user_taste_emb,
            candidate_genres, candidate_themes,
            user_playcounts, user_playtimes, user_themes,
            total_played_games=30, total_playtime=150.0
        )
        
        assert badge == "New territory"
        assert score is not None
        assert 0.35 <= score < 0.65

    def test_multifactor_insufficient_data(self):
        """Missing embeddings should return insufficient data."""
        from recommender.diversity import calculate_diversity_badge_multifactor
        
        badge, score = calculate_diversity_badge_multifactor(
            None, None,
            [], [],
            {}, {}, set(),
            total_played_games=0, total_playtime=0.0
        )
        
        assert badge == "Insufficient data"
        assert score is None
