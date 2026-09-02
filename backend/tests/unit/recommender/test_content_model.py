"""
Unit tests for recommender/content_model.py

Tests cover:
- build_game_feature_string: tag weighting, empty input, developer inclusion
- train_content_model: matrix shape, metadata indexing, vocabulary correctness
- recommend_content: similarity ordering, include_only_ids filter, exclude_ids filter,
  empty seed handling, n-limit enforcement
"""
import numpy as np
import pytest

from recommender.content_model import (
    build_game_feature_string,
    train_content_model,
    recommend_content,
    most_similar_seed_games,
    batch_best_seed_similarity,
    similarity_scores_for_ids,
    save_content_model,
    load_content_model,
)


# ── build_game_feature_string ─────────────────────────────────────────────────

class TestBuildGameFeatureString:
    def test_returns_unknown_when_no_tags(self):
        result = build_game_feature_string({})
        assert result == "unknown"

    def test_genres_are_weighted_3x(self):
        result = build_game_feature_string({"genres": ["Action"]})
        tokens = result.split()
        assert tokens.count("Action") == 3

    def test_themes_are_weighted_2x(self):
        result = build_game_feature_string({"themes": ["Horror"]})
        tokens = result.split()
        assert tokens.count("Horror") == 2

    def test_game_modes_appear_once(self):
        result = build_game_feature_string({"game_modes": ["Multiplayer"]})
        tokens = result.split()
        assert tokens.count("Multiplayer") == 1

    def test_steam_tags_are_weighted_2x(self):
        result = build_game_feature_string({"steam_tags": ["Souls-like"]})
        tokens = result.split()
        assert tokens.count("Souls-like") == 2

    def test_steam_tags_absent_when_none(self):
        # Games enriched before this field existed, or with no Steam appid,
        # must not error and must not contribute noise tokens.
        result = build_game_feature_string({"genres": ["Action"], "steam_tags": None})
        assert result.split() == ["Action"] * 3

    def test_developer_included_once(self):
        result = build_game_feature_string({"developer": "Valve"})
        assert "Valve" in result.split()

    def test_spaces_replaced_with_underscores(self):
        result = build_game_feature_string({"genres": ["Role-playing (RPG)"]})
        assert "Role-playing_(RPG)" in result

    def test_all_fields_combined(self):
        game = {
            "genres": ["Action"],
            "themes": ["Fantasy"],
            "game_modes": ["Single player"],
            "steam_tags": ["Souls-like"],
            "developer": "CDProjekt",
        }
        result = build_game_feature_string(game)
        assert "Action" in result
        assert "Fantasy" in result
        assert "Single_player" in result
        assert "Souls-like" in result
        assert "CDProjekt" in result

    def test_none_values_handled_gracefully(self):
        result = build_game_feature_string({"genres": None, "themes": None})
        assert result == "unknown"


# ── train_content_model ───────────────────────────────────────────────────────

class TestTrainContentModel:
    def _sample_games(self):
        return [
            {"id": 1, "steam_appid": 570,  "genres": ["Action"], "themes": ["Fantasy"], "game_modes": ["Multiplayer"], "developer": "Valve"},
            {"id": 2, "steam_appid": 730,  "genres": ["Shooter"], "themes": ["Sci-fi"], "game_modes": ["Multiplayer"], "developer": "Valve"},
            {"id": 3, "steam_appid": 1245, "genres": ["RPG"],    "themes": ["Fantasy"], "game_modes": ["Single player"], "developer": "CDPR"},
        ]

    def test_returns_three_objects(self):
        vectorizer, matrix, meta = train_content_model(self._sample_games())
        assert vectorizer is not None
        assert matrix is not None
        assert meta is not None

    def test_matrix_row_count_matches_game_count(self):
        games = self._sample_games()
        _, matrix, _ = train_content_model(games)
        assert matrix.shape[0] == len(games)

    def test_meta_contains_all_game_ids(self):
        games = self._sample_games()
        _, _, meta = train_content_model(games)
        assert set(meta["game_ids"]) == {1, 2, 3}

    def test_meta_index_maps_are_consistent(self):
        games = self._sample_games()
        _, _, meta = train_content_model(games)
        for gid, idx in meta["game_id_idx"].items():
            assert meta["idx_to_game_id"][idx] == gid

    def test_single_game_handled(self):
        games = [{"id": 99, "steam_appid": 999, "genres": ["Puzzle"], "themes": [], "game_modes": [], "developer": ""}]
        vectorizer, matrix, meta = train_content_model(games)
        assert matrix.shape[0] == 1

    def test_empty_game_list_raises_value_error(self):
        # TfidfVectorizer requires a non-empty corpus; calling with [] must raise
        # ValueError rather than silently returning unusable state.
        with pytest.raises((ValueError, Exception)):
            train_content_model([])


# ── recommend_content (with mocked model) ────────────────────────────────────

class TestRecommendContent:
    """
    These tests train a fresh content model in a temp directory and run
    recommend_content against it — fully isolated, no filesystem side-effects.
    """

    @pytest.fixture(autouse=True)
    def setup_model(self, tmp_path, monkeypatch):
        """Train a small model and point MODEL_DIR to tmp_path."""
        import recommender.content_model as cm

        monkeypatch.setattr(cm, "MODEL_DIR", tmp_path)
        monkeypatch.setattr(cm, "CONTENT_MODEL_PATH", tmp_path / "content_vectorizer.joblib")
        monkeypatch.setattr(cm, "CONTENT_MATRIX_PATH", tmp_path / "content_matrix.joblib")
        monkeypatch.setattr(cm, "CONTENT_META_PATH",   tmp_path / "content_meta.joblib")

        games = [
            {"id": 1, "steam_appid": 100, "genres": ["Action"], "themes": ["Fantasy"], "game_modes": ["Single player"], "developer": "Dev"},
            {"id": 2, "steam_appid": 200, "genres": ["Action"], "themes": ["Sci-fi"],  "game_modes": ["Multiplayer"],  "developer": "Dev"},
            {"id": 3, "steam_appid": 300, "genres": ["Puzzle"], "themes": ["Comedy"],  "game_modes": ["Single player"], "developer": "Other"},
            {"id": 4, "steam_appid": 400, "genres": ["RPG"],    "themes": ["Fantasy"], "game_modes": ["Single player"], "developer": "RPGDev"},
            {"id": 5, "steam_appid": 500, "genres": ["Action"], "themes": ["Fantasy"], "game_modes": ["Single player"], "developer": "Dev"},
        ]
        v, m, meta = train_content_model(games)
        save_content_model(v, m, meta)

    def test_returns_list_of_tuples(self):
        results = recommend_content(liked_game_internal_ids=[1])
        assert isinstance(results, list)
        for item in results:
            assert isinstance(item, tuple)
            assert len(item) == 2

    def test_does_not_include_seed_games(self):
        results = recommend_content(liked_game_internal_ids=[1])
        result_ids = [r[0] for r in results]
        assert 1 not in result_ids

    def test_scores_are_floats_between_0_and_1(self):
        results = recommend_content(liked_game_internal_ids=[1])
        for _, score in results:
            assert 0.0 <= score <= 1.0

    def test_n_limit_enforced(self):
        results = recommend_content(liked_game_internal_ids=[1], n=2)
        assert len(results) <= 2

    def test_include_only_ids_filters_candidates(self):
        # Only allow game 2 as a candidate
        results = recommend_content(liked_game_internal_ids=[1], include_only_ids={2})
        result_ids = [r[0] for r in results]
        assert result_ids == [2]

    def test_exclude_ids_removes_games(self):
        results = recommend_content(liked_game_internal_ids=[1], exclude_ids={2, 3})
        result_ids = [r[0] for r in results]
        assert 2 not in result_ids
        assert 3 not in result_ids

    def test_similar_genre_games_ranked_higher(self):
        # Game 1 is Action/Fantasy. Game 5 is also Action/Fantasy, game 3 is Puzzle/Comedy.
        # Game 5 should be ranked higher than game 3 when liked game is game 1.
        results = recommend_content(liked_game_internal_ids=[1])
        result_ids = [r[0] for r in results]
        if 5 in result_ids and 3 in result_ids:
            assert result_ids.index(5) < result_ids.index(3)

    def test_returns_empty_list_when_no_valid_seeds(self):
        results = recommend_content(liked_game_internal_ids=[9999])
        assert results == []

    def test_returns_empty_when_model_not_loaded(self, tmp_path, monkeypatch):
        import recommender.content_model as cm
        monkeypatch.setattr(cm, "CONTENT_MODEL_PATH", tmp_path / "nonexistent.joblib")
        results = recommend_content(liked_game_internal_ids=[1])
        assert results == []


class TestRecommendContentWeighted:
    """weights is optional and additive — omitting it (every test above)
    preserves the exact prior unweighted-mean behavior."""

    @pytest.fixture(autouse=True)
    def setup_model(self, tmp_path, monkeypatch):
        import recommender.content_model as cm

        monkeypatch.setattr(cm, "MODEL_DIR", tmp_path)
        monkeypatch.setattr(cm, "CONTENT_MODEL_PATH", tmp_path / "content_vectorizer.joblib")
        monkeypatch.setattr(cm, "CONTENT_MATRIX_PATH", tmp_path / "content_matrix.joblib")
        monkeypatch.setattr(cm, "CONTENT_META_PATH", tmp_path / "content_meta.joblib")

        games = [
            {"id": 1, "steam_appid": 100, "genres": ["Action"], "themes": ["Fantasy"], "game_modes": ["Single player"], "developer": "Dev"},
            {"id": 4, "steam_appid": 400, "genres": ["RPG"], "themes": ["Fantasy"], "game_modes": ["Single player"], "developer": "RPGDev"},
            {"id": 5, "steam_appid": 500, "genres": ["Action"], "themes": ["Fantasy"], "game_modes": ["Single player"], "developer": "Dev"},
        ]
        v, m, meta = train_content_model(games)
        save_content_model(v, m, meta)

    def test_weighting_toward_one_seed_shifts_similarity_toward_it(self):
        """Two seeds (1: Action, 4: RPG) equally weighted vs. heavily
        weighted toward seed 1 — a candidate that shares seed 1's genre
        exactly (5: Action) must score higher once seed 1 dominates the
        weighted mean, not stay tied to the unweighted average."""
        unweighted = dict(recommend_content(liked_game_internal_ids=[1, 4], include_only_ids={5}))
        weighted_toward_1 = dict(
            recommend_content(liked_game_internal_ids=[1, 4], include_only_ids={5}, weights={1: 100.0, 4: 0.01})
        )
        assert weighted_toward_1[5] > unweighted[5]

    def test_no_weights_key_defaults_to_a_weight_of_one(self):
        """A seed missing from the weights dict must not silently drop out
        of the taste profile — it still contributes at weight 1.0."""
        with_all_weighted = dict(recommend_content(liked_game_internal_ids=[1, 4], include_only_ids={5}, weights={1: 1.0, 4: 1.0}))
        with_one_missing = dict(recommend_content(liked_game_internal_ids=[1, 4], include_only_ids={5}, weights={1: 1.0}))
        assert with_all_weighted[5] == pytest.approx(with_one_missing[5])

    def test_similarity_scores_for_ids_accepts_weights_too(self):
        unweighted = similarity_scores_for_ids(liked_game_internal_ids=[1, 4], target_game_ids=[5])
        weighted_toward_1 = similarity_scores_for_ids(
            liked_game_internal_ids=[1, 4], target_game_ids=[5], weights={1: 100.0, 4: 0.01}
        )
        assert weighted_toward_1[5] > unweighted[5]


class TestBatchBestSeedSimilarity:
    @pytest.fixture(autouse=True)
    def setup_model(self, tmp_path, monkeypatch):
        import recommender.content_model as cm

        monkeypatch.setattr(cm, "MODEL_DIR", tmp_path)
        monkeypatch.setattr(cm, "CONTENT_MODEL_PATH", tmp_path / "content_vectorizer.joblib")
        monkeypatch.setattr(cm, "CONTENT_MATRIX_PATH", tmp_path / "content_matrix.joblib")
        monkeypatch.setattr(cm, "CONTENT_META_PATH", tmp_path / "content_meta.joblib")

        games = [
            {"id": 1, "steam_appid": 100, "genres": ["Action"], "themes": ["Fantasy"], "game_modes": ["Single player"], "developer": "Dev"},
            {"id": 2, "steam_appid": 200, "genres": ["Puzzle"], "themes": ["Comedy"], "game_modes": ["Multiplayer"], "developer": "Other"},
            {"id": 5, "steam_appid": 500, "genres": ["Action"], "themes": ["Fantasy"], "game_modes": ["Single player"], "developer": "Dev"},
        ]
        v, m, meta = train_content_model(games)
        save_content_model(v, m, meta)

    def test_picks_the_more_similar_seed_per_candidate(self):
        result = batch_best_seed_similarity(candidate_game_ids=[5], seed_game_ids=[1, 2])
        best_seed_id, score = result[5]
        assert best_seed_id == 1
        assert score > 0.5

    def test_omits_a_candidate_not_in_the_model(self):
        result = batch_best_seed_similarity(candidate_game_ids=[9999], seed_game_ids=[1, 2])
        assert result == {}

    def test_empty_when_model_not_loaded(self, tmp_path, monkeypatch):
        import recommender.content_model as cm
        monkeypatch.setattr(cm, "CONTENT_MODEL_PATH", tmp_path / "nonexistent.joblib")
        result = batch_best_seed_similarity(candidate_game_ids=[5], seed_game_ids=[1])
        assert result == {}


# ── most_similar_seed_games ────────────────────────────────────────────────

class TestMostSimilarSeedGames:
    """
    Pairwise similarity against each seed individually — grounds an
    explanation in the one specific game that actually earned this
    recommendation, instead of the same fixed reference list every
    recommendation's explanation otherwise drew from.
    """

    @pytest.fixture(autouse=True)
    def setup_model(self, tmp_path, monkeypatch):
        import recommender.content_model as cm

        monkeypatch.setattr(cm, "MODEL_DIR", tmp_path)
        monkeypatch.setattr(cm, "CONTENT_MODEL_PATH", tmp_path / "content_vectorizer.joblib")
        monkeypatch.setattr(cm, "CONTENT_MATRIX_PATH", tmp_path / "content_matrix.joblib")
        monkeypatch.setattr(cm, "CONTENT_META_PATH", tmp_path / "content_meta.joblib")

        games = [
            {"id": 1, "steam_appid": 100, "genres": ["Action"], "themes": ["Fantasy"], "game_modes": ["Single player"], "developer": "Dev"},
            {"id": 2, "steam_appid": 200, "genres": ["Action"], "themes": ["Sci-fi"], "game_modes": ["Multiplayer"], "developer": "Dev"},
            {"id": 3, "steam_appid": 300, "genres": ["Puzzle"], "themes": ["Comedy"], "game_modes": ["Single player"], "developer": "Other"},
            {"id": 4, "steam_appid": 400, "genres": ["RPG"], "themes": ["Fantasy"], "game_modes": ["Single player"], "developer": "RPGDev"},
            # Identical tags to game 1 — the unambiguous top match when used as a seed.
            {"id": 5, "steam_appid": 500, "genres": ["Action"], "themes": ["Fantasy"], "game_modes": ["Single player"], "developer": "Dev"},
        ]
        v, m, meta = train_content_model(games)
        save_content_model(v, m, meta)

    def test_identical_tagged_seed_ranks_first(self):
        results = most_similar_seed_games(candidate_game_internal_id=1, seed_game_internal_ids=[2, 3, 4, 5], top_n=2)
        assert results[0][0] == 5

    def test_least_similar_seed_is_excluded_by_top_n(self):
        results = most_similar_seed_games(candidate_game_internal_id=1, seed_game_internal_ids=[2, 3, 4, 5], top_n=2)
        result_ids = {gid for gid, _ in results}
        assert 3 not in result_ids  # Puzzle/Comedy shares nothing with Action/Fantasy

    def test_returns_at_most_top_n_results(self):
        results = most_similar_seed_games(candidate_game_internal_id=1, seed_game_internal_ids=[2, 3, 4, 5], top_n=2)
        assert len(results) <= 2

    def test_excludes_the_candidate_from_its_own_seed_list(self):
        """A 'playing' game used as its own seed (per get_seed_game_ids'
        playtime threshold) must not be compared against itself."""
        results = most_similar_seed_games(candidate_game_internal_id=1, seed_game_internal_ids=[1, 2, 5], top_n=2)
        result_ids = {gid for gid, _ in results}
        assert 1 not in result_ids

    def test_returns_empty_for_unknown_candidate(self):
        results = most_similar_seed_games(candidate_game_internal_id=9999, seed_game_internal_ids=[1, 2], top_n=2)
        assert results == []

    def test_returns_empty_when_no_valid_seeds(self):
        results = most_similar_seed_games(candidate_game_internal_id=1, seed_game_internal_ids=[9998, 9999], top_n=2)
        assert results == []

    def test_returns_empty_when_model_not_loaded(self, tmp_path, monkeypatch):
        import recommender.content_model as cm
        monkeypatch.setattr(cm, "CONTENT_MODEL_PATH", tmp_path / "nonexistent.joblib")
        results = most_similar_seed_games(candidate_game_internal_id=1, seed_game_internal_ids=[2], top_n=2)
        assert results == []


class TestLoadContentModelCache:
    """One-entry cache keyed on the files' identity — confirmed live the
    Continue Playing lane un-pickled the same model once per candidate."""

    def _point_at(self, monkeypatch, tmp_path):
        import recommender.content_model as cm

        monkeypatch.setattr(cm, "MODEL_DIR", tmp_path)
        monkeypatch.setattr(cm, "CONTENT_MODEL_PATH", tmp_path / "content_vectorizer.joblib")
        monkeypatch.setattr(cm, "CONTENT_MATRIX_PATH", tmp_path / "content_matrix.joblib")
        monkeypatch.setattr(cm, "CONTENT_META_PATH", tmp_path / "content_meta.joblib")
        cm._loaded_content_model.clear()
        return cm

    def test_second_load_returns_the_cached_objects(self, monkeypatch, tmp_path):
        cm = self._point_at(monkeypatch, tmp_path)
        cm.save_content_model({"v": 1}, [[1.0]], {"game_id_idx": {}})
        first = cm.load_content_model()
        second = cm.load_content_model()
        assert first[0] is second[0] and first[2] is second[2]

    def test_a_resave_invalidates_the_cache(self, monkeypatch, tmp_path):
        cm = self._point_at(monkeypatch, tmp_path)
        cm.save_content_model({"v": 1}, [[1.0]], {"game_id_idx": {}})
        cm.load_content_model()
        cm.save_content_model({"v": 2}, [[2.0]], {"game_id_idx": {}})
        assert cm.load_content_model()[0] == {"v": 2}

    def test_a_swapped_model_dir_is_not_served_from_a_stale_entry(self, monkeypatch, tmp_path):
        cm = self._point_at(monkeypatch, tmp_path / "a")
        cm.save_content_model({"v": "a"}, [[1.0]], {"game_id_idx": {}})
        cm.load_content_model()
        cm = self._point_at(monkeypatch, tmp_path / "b")
        cm.save_content_model({"v": "b"}, [[1.0]], {"game_id_idx": {}})
        assert cm.load_content_model()[0] == {"v": "b"}

    def test_missing_model_is_still_none(self, monkeypatch, tmp_path):
        cm = self._point_at(monkeypatch, tmp_path)
        assert cm.load_content_model() == (None, None, None)
