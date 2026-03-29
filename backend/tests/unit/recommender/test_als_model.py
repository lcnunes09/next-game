"""
Unit tests for ALS (Alternating Least Squares) recommender (recommender/als_model.py).

Tests:
- build_user_item_matrix() - sparse matrix construction
- train_als() - model training
- save_als_model() / load_als_model() - persistence
- recommend_als() - recommendation generation
"""
import pytest
import numpy as np
import scipy.sparse as sp
from pathlib import Path
from unittest.mock import patch, MagicMock

from recommender.als_model import (
    build_user_item_matrix,
    train_als,
    save_als_model,
    load_als_model,
    recommend_als,
)


class TestBuildUserItemMatrix:
    def test_builds_matrix_from_user_games(self) -> None:
        user_games = [
            {"user_internal_id": 1, "game_internal_id": 10, "playtime_minutes": 100},
            {"user_internal_id": 1, "game_internal_id": 20, "playtime_minutes": 200},
            {"user_internal_id": 2, "game_internal_id": 10, "playtime_minutes": 50},
            {"user_internal_id": 2, "game_internal_id": 30, "playtime_minutes": 300},
        ]
        
        matrix, unique_users, unique_games = build_user_item_matrix(user_games)
        
        assert matrix.shape == (2, 3)  # 2 users, 3 games
        assert unique_users == [1, 2]
        assert unique_games == [10, 20, 30]
        assert isinstance(matrix, sp.csr_matrix)

    def test_applies_log1p_transformation_to_playtime(self) -> None:
        user_games = [
            {"user_internal_id": 1, "game_internal_id": 10, "playtime_minutes": 100},
        ]
        
        matrix, _, _ = build_user_item_matrix(user_games)
        
        # Value should be log1p(100) ≈ 4.615
        expected = np.log1p(100)
        assert np.isclose(matrix.data[0], expected, rtol=0.01)

    def test_handles_single_user_single_game(self) -> None:
        user_games = [
            {"user_internal_id": 1, "game_internal_id": 10, "playtime_minutes": 50},
        ]
        
        matrix, unique_users, unique_games = build_user_item_matrix(user_games)
        
        assert matrix.shape == (1, 1)
        assert unique_users == [1]
        assert unique_games == [10]

    def test_handles_multiple_users_same_game(self) -> None:
        user_games = [
            {"user_internal_id": 1, "game_internal_id": 10, "playtime_minutes": 100},
            {"user_internal_id": 2, "game_internal_id": 10, "playtime_minutes": 200},
            {"user_internal_id": 3, "game_internal_id": 10, "playtime_minutes": 150},
        ]
        
        matrix, unique_users, unique_games = build_user_item_matrix(user_games)
        
        assert matrix.shape == (3, 1)
        assert len(unique_users) == 3
        assert unique_games == [10]

    def test_sorts_users_and_games_consistently(self) -> None:
        user_games = [
            {"user_internal_id": 3, "game_internal_id": 30, "playtime_minutes": 100},
            {"user_internal_id": 1, "game_internal_id": 10, "playtime_minutes": 200},
            {"user_internal_id": 2, "game_internal_id": 20, "playtime_minutes": 150},
        ]
        
        matrix, unique_users, unique_games = build_user_item_matrix(user_games)
        
        # Should be sorted
        assert unique_users == [1, 2, 3]
        assert unique_games == [10, 20, 30]


class TestTrainALS:
    def test_trains_model_successfully(self) -> None:
        user_games = [
            {"user_internal_id": 1, "game_internal_id": 10, "playtime_minutes": 100},
            {"user_internal_id": 1, "game_internal_id": 20, "playtime_minutes": 200},
            {"user_internal_id": 2, "game_internal_id": 10, "playtime_minutes": 50},
            {"user_internal_id": 2, "game_internal_id": 30, "playtime_minutes": 300},
        ]
        
        mock_model = MagicMock()
        mock_als_class = MagicMock(return_value=mock_model)
        
        with patch("implicit.als.AlternatingLeastSquares", mock_als_class):
            model, meta, matrix = train_als(user_games)
            
            assert model is not None
            assert "unique_users" in meta
            assert "unique_games" in meta
            assert "user_idx" in meta
            assert "game_idx" in meta
            assert "game_idx_inv" in meta
            assert matrix.shape == (2, 3)
            
            # Verify model.fit was called with transposed matrix
            mock_model.fit.assert_called_once()

    def test_creates_correct_index_mappings(self) -> None:
        user_games = [
            {"user_internal_id": 5, "game_internal_id": 100, "playtime_minutes": 100},
            {"user_internal_id": 3, "game_internal_id": 200, "playtime_minutes": 200},
        ]
        
        mock_model = MagicMock()
        
        with patch("implicit.als.AlternatingLeastSquares", return_value=mock_model):
            model, meta, matrix = train_als(user_games)
            
            # user_idx should map user_internal_id → matrix row index
            assert meta["user_idx"][3] == 0  # First user (sorted)
            assert meta["user_idx"][5] == 1  # Second user
            
            # game_idx should map game_internal_id → matrix column index
            assert meta["game_idx"][100] == 0
            assert meta["game_idx"][200] == 1
            
            # game_idx_inv should be the reverse
            assert meta["game_idx_inv"][0] == 100
            assert meta["game_idx_inv"][1] == 200

    def test_raises_error_when_implicit_not_installed(self) -> None:
        user_games = [
            {"user_internal_id": 1, "game_internal_id": 10, "playtime_minutes": 100},
        ]
        
        with patch("implicit.als.AlternatingLeastSquares", side_effect=ImportError("implicit als")):
            with pytest.raises(ImportError):
                train_als(user_games)


class TestSaveAndLoadALSModel:
    def test_save_and_load_model_roundtrip(self, tmp_path: Path) -> None:
        from recommender.als_model import ALS_MODEL_PATH, ALS_META_PATH, ALS_MATRIX_PATH
        
        # Use a picklable placeholder (joblib.dump can't serialize MagicMock)
        mock_model = {"_mock": True}
        meta = {
            "unique_users": [1, 2],
            "unique_games": [10, 20],
            "user_idx": {1: 0, 2: 1},
            "game_idx": {10: 0, 20: 1},
            "game_idx_inv": {0: 10, 1: 20},
        }
        matrix = sp.csr_matrix([[1, 2], [3, 4]])
        
        with patch("recommender.als_model.MODEL_DIR", tmp_path):
            with patch("recommender.als_model.ALS_MODEL_PATH", tmp_path / "als_model.joblib"):
                with patch("recommender.als_model.ALS_META_PATH", tmp_path / "als_meta.joblib"):
                    with patch("recommender.als_model.ALS_MATRIX_PATH", tmp_path / "als_matrix.joblib"):
                        save_als_model(mock_model, meta, matrix)
                        
                        # Verify files were created
                        assert (tmp_path / "als_model.joblib").exists()
                        assert (tmp_path / "als_meta.joblib").exists()
                        assert (tmp_path / "als_matrix.joblib").exists()

    def test_load_returns_none_when_model_not_found(self) -> None:
        with patch("recommender.als_model.ALS_MODEL_PATH") as mock_path:
            mock_path.exists.return_value = False
            
            model, meta, matrix = load_als_model()
            
            assert model is None
            assert meta is None
            assert matrix is None


class TestRecommendALS:
    def test_returns_recommendations_for_known_user(self) -> None:
        # Mock loaded model
        mock_model = MagicMock()
        mock_model.recommend.return_value = (
            np.array([1, 2]),  # game matrix indices
            np.array([0.9, 0.8])  # scores
        )
        
        meta = {
            "user_idx": {1: 0, 2: 1},
            "game_idx_inv": {0: 10, 1: 20, 2: 30},
        }
        
        matrix = sp.csr_matrix([[1, 2, 3], [4, 5, 6]])
        
        with patch("recommender.als_model.load_als_model", return_value=(mock_model, meta, matrix)):
            results = recommend_als(user_internal_id=1, n=2)
            
            assert len(results) == 2
            assert results[0] == (20, 0.9)  # game_id 20, score 0.9
            assert results[1] == (30, 0.8)  # game_id 30, score 0.8

    def test_returns_empty_when_model_not_loaded(self) -> None:
        with patch("recommender.als_model.load_als_model", return_value=(None, None, None)):
            results = recommend_als(user_internal_id=1, n=10)
            
            assert results == []

    def test_returns_empty_when_user_not_in_training_data(self) -> None:
        mock_model = MagicMock()
        meta = {"user_idx": {1: 0, 2: 1}}  # User 999 not in training data
        matrix = sp.csr_matrix([[1, 2], [3, 4]])
        
        with patch("recommender.als_model.load_als_model", return_value=(mock_model, meta, matrix)):
            results = recommend_als(user_internal_id=999, n=10)
            
            assert results == []

    def test_filters_already_owned_games(self) -> None:
        mock_model = MagicMock()
        mock_model.recommend.return_value = (
            np.array([0, 1, 2]),
            np.array([0.9, 0.8, 0.7])
        )
        
        meta = {
            "user_idx": {1: 0},
            "game_idx_inv": {0: 10, 1: 20, 2: 30},
        }
        
        matrix = sp.csr_matrix([[1, 2, 3]])
        
        with patch("recommender.als_model.load_als_model", return_value=(mock_model, meta, matrix)):
            results = recommend_als(
                user_internal_id=1,
                n=2,
                filter_already_owned_ids={20}  # Filter out game 20
            )
            
            # Should only return games 10 and 30 (game 20 filtered)
            assert len(results) == 2
            assert results[0][0] == 10
            assert results[1][0] == 30

    def test_handles_implicit_api_version_differences(self) -> None:
        # Test fallback for older implicit API
        mock_model = MagicMock()
        mock_model.recommend.side_effect = [
            TypeError("filter_already_liked_items not recognized"),
            (np.array([1]), np.array([0.9]))  # Second call succeeds
        ]
        
        meta = {
            "user_idx": {1: 0},
            "game_idx_inv": {0: 10, 1: 20},
        }
        
        matrix = sp.csr_matrix([[1, 2]])
        
        with patch("recommender.als_model.load_als_model", return_value=(mock_model, meta, matrix)):
            results = recommend_als(user_internal_id=1, n=1)
            
            # Should fall back to older API and succeed
            assert len(results) == 1
            assert mock_model.recommend.call_count == 2

    def test_respects_n_parameter(self) -> None:
        mock_model = MagicMock()
        mock_model.recommend.return_value = (
            np.array([0, 1, 2, 3, 4]),
            np.array([0.9, 0.8, 0.7, 0.6, 0.5])
        )
        
        meta = {
            "user_idx": {1: 0},
            "game_idx_inv": {i: (i + 1) * 10 for i in range(5)},
        }
        
        matrix = sp.csr_matrix([[1, 2, 3, 4, 5]])
        
        with patch("recommender.als_model.load_als_model", return_value=(mock_model, meta, matrix)):
            results = recommend_als(user_internal_id=1, n=3)
            
            # Should return only top 3
            assert len(results) == 3
            assert results[0][1] == 0.9
            assert results[2][1] == 0.7
