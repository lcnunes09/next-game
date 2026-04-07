"""
Unit tests for recommender/diversity.py
"""
import pytest
import numpy as np
from recommender.diversity import (
    jaccard_similarity,
    compute_genre_similarity,
    mmr_rerank,
    calculate_diversity_badge,
    calculate_diversity_badge_semantic,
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
        candidate_themes = ["Fantasy"]
        user_top_genres = ["Action", "RPG", "Strategy"]
        user_top_themes = ["Fantasy", "Sci-fi"]
        # Combined tags: candidate={Action, RPG, Adventure, Fantasy}, user={Action, RPG, Strategy, Fantasy, Sci-fi}
        # Jaccard = 3/6 = 0.5 → Familiar (>= 0.4)
        badge = calculate_diversity_badge(
            candidate_genres, candidate_themes, user_top_genres, user_top_themes,
            similarity_threshold_familiar=0.4, similarity_threshold_new=0.15
        )
        assert badge == "Familiar"

    def test_hidden_gem_low_overlap(self):
        candidate_genres = ["Puzzle", "Indie"]
        candidate_themes = ["Horror"]
        user_top_genres = ["Action", "RPG", "Strategy"]
        user_top_themes = ["Fantasy", "Sci-fi"]
        # Combined tags: candidate={Puzzle, Indie, Horror}, user={Action, RPG, Strategy, Fantasy, Sci-fi}
        # Jaccard = 0/8 = 0.0 → Hidden gem (<= 0.15)
        badge = calculate_diversity_badge(
            candidate_genres, candidate_themes, user_top_genres, user_top_themes,
            similarity_threshold_familiar=0.4, similarity_threshold_new=0.15
        )
        assert badge == "Hidden gem"

    def test_new_territory_moderate_overlap(self):
        candidate_genres = ["Action", "Puzzle"]
        candidate_themes = ["Fantasy"]
        user_top_genres = ["Action", "RPG", "Strategy"]
        user_top_themes = ["Fantasy", "Sci-fi"]
        # Combined tags: candidate={Action, Puzzle, Fantasy}, user={Action, RPG, Strategy, Fantasy, Sci-fi}
        # Jaccard = 2/6 ≈ 0.33 → New territory (between 0.15 and 0.4)
        badge = calculate_diversity_badge(
            candidate_genres, candidate_themes, user_top_genres, user_top_themes,
            similarity_threshold_familiar=0.4, similarity_threshold_new=0.15
        )
        assert badge == "New territory"

    def test_empty_candidate_tags(self):
        badge = calculate_diversity_badge([], [], ["Action", "RPG"], ["Fantasy"])
        assert badge == "New territory"

    def test_empty_user_tags(self):
        badge = calculate_diversity_badge(["Action"], ["Fantasy"], [], [])
        # Jaccard = 0.0 → Hidden gem
        assert badge == "Hidden gem"

    def test_both_empty(self):
        badge = calculate_diversity_badge([], [], [], [])
        assert badge == "New territory"

    def test_threshold_boundary_familiar(self):
        # Exactly at threshold (0.4)
        candidate_genres = ["Action", "RPG"]
        candidate_themes = []
        user_top_genres = ["Action", "RPG", "Strategy", "Puzzle", "Indie"]
        user_top_themes = []
        # Jaccard = 2/5 = 0.4 → Familiar (>= 0.4)
        badge = calculate_diversity_badge(
            candidate_genres, candidate_themes, user_top_genres, user_top_themes,
            similarity_threshold_familiar=0.4, similarity_threshold_new=0.15
        )
        assert badge == "Familiar"

    def test_threshold_boundary_hidden_gem(self):
        # Exactly at threshold (0.15)
        candidate_genres = ["Action"]
        candidate_themes = []
        user_top_genres = ["Action", "RPG", "Strategy", "Puzzle", "Indie", "Shooter"]
        user_top_themes = []
        # Jaccard = 1/6 ≈ 0.167 → New territory (> 0.15)
        badge = calculate_diversity_badge(
            candidate_genres, candidate_themes, user_top_genres, user_top_themes,
            similarity_threshold_familiar=0.4, similarity_threshold_new=0.15
        )
        assert badge == "New territory"
        
        # Just below threshold
        candidate_genres = ["Action"]
        candidate_themes = []
        user_top_genres = ["Action", "RPG", "Strategy", "Puzzle", "Indie", "Shooter", "Fighting"]
        user_top_themes = []
        # Jaccard = 1/7 ≈ 0.143 → Hidden gem (<= 0.15)
        badge = calculate_diversity_badge(
            candidate_genres, candidate_themes, user_top_genres, user_top_themes,
            similarity_threshold_familiar=0.4, similarity_threshold_new=0.15
        )
        assert badge == "Hidden gem"
    
    def test_themes_boost_similarity(self):
        # Themes can push a game from Hidden gem to New territory
        candidate_genres = ["Puzzle"]
        candidate_themes = ["Fantasy", "Action"]
        user_top_genres = ["RPG", "Strategy", "Shooter"]
        user_top_themes = ["Fantasy", "Sci-fi"]
        # Without themes: Jaccard = 0/4 = 0.0 → Hidden gem
        # With themes: candidate={Puzzle, Fantasy, Action}, user={RPG, Strategy, Shooter, Fantasy, Sci-fi}
        # Jaccard = 1/7 ≈ 0.143 → Hidden gem (but closer to threshold)
        badge = calculate_diversity_badge(
            candidate_genres, candidate_themes, user_top_genres, user_top_themes,
            similarity_threshold_familiar=0.4, similarity_threshold_new=0.15
        )
        assert badge == "Hidden gem"
        
        # With more theme overlap
        candidate_themes_more = ["Fantasy", "Sci-fi"]
        # candidate={Puzzle, Fantasy, Sci-fi}, user={RPG, Strategy, Shooter, Fantasy, Sci-fi}
        # Jaccard = 2/6 ≈ 0.33 → New territory
        badge = calculate_diversity_badge(
            candidate_genres, candidate_themes_more, user_top_genres, user_top_themes,
            similarity_threshold_familiar=0.4, similarity_threshold_new=0.15
        )
        assert badge == "New territory"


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


class TestCalculateDiversityBadgeSemantic:
    def test_familiar_high_similarity(self):
        # Similar embeddings (cosine ~0.95)
        candidate = np.array([0.8, 0.6, 0.0])
        user_taste = np.array([0.9, 0.5, 0.1])
        badge, score = calculate_diversity_badge_semantic(candidate, user_taste)
        assert badge == "Familiar"
        assert score is not None
        assert score > 0.6

    def test_hidden_gem_low_similarity(self):
        # Orthogonal embeddings (cosine ~0.0)
        candidate = np.array([1.0, 0.0, 0.0])
        user_taste = np.array([0.0, 1.0, 0.0])
        badge, score = calculate_diversity_badge_semantic(candidate, user_taste)
        assert badge == "Hidden gem"
        assert score is not None
        assert score < 0.3

    def test_new_territory_moderate_similarity(self):
        # Moderate similarity (cosine ~0.5)
        candidate = np.array([0.7, 0.7, 0.0])
        user_taste = np.array([0.7, 0.0, 0.7])
        badge, score = calculate_diversity_badge_semantic(candidate, user_taste)
        assert badge == "New territory"
        assert score is not None
        assert 0.3 <= score <= 0.6

    def test_insufficient_data_no_candidate_embedding(self):
        user_taste = np.array([1.0, 0.0, 0.0])
        badge, score = calculate_diversity_badge_semantic(None, user_taste)
        assert badge == "Insufficient data"
        assert score is None

    def test_insufficient_data_no_user_embedding(self):
        candidate = np.array([1.0, 0.0, 0.0])
        badge, score = calculate_diversity_badge_semantic(candidate, None)
        assert badge == "Insufficient data"
        assert score is None

    def test_insufficient_data_both_none(self):
        badge, score = calculate_diversity_badge_semantic(None, None)
        assert badge == "Insufficient data"
        assert score is None

    def test_threshold_boundary_familiar(self):
        # Exactly at threshold (0.6)
        # cos(53.13°) ≈ 0.6
        candidate = np.array([0.6, 0.8, 0.0])
        user_taste = np.array([1.0, 0.0, 0.0])
        badge, score = calculate_diversity_badge_semantic(candidate, user_taste)
        assert badge == "Familiar"
        assert score is not None
        assert score >= 0.6

    def test_threshold_boundary_hidden_gem(self):
        # Just below threshold (< 0.3)
        # Use nearly orthogonal vectors
        candidate = np.array([0.2, 0.98, 0.0])
        user_taste = np.array([1.0, 0.0, 0.0])
        badge, score = calculate_diversity_badge_semantic(candidate, user_taste)
        assert badge == "Hidden gem"
        assert score is not None
        assert score < 0.3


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
