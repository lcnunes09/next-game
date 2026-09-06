"""
Unit tests for logistic regression ranker (see specs/enhanced-recommendations.md Phase 2).
"""
import pytest
import numpy as np
from sklearn.preprocessing import StandardScaler
from recommender.logistic_ranker import (
    prepare_training_data,
    train_logistic_ranker,
    predict_scores,
    save_ranker_model,
    load_ranker_model,
)


def test_prepare_training_data():
    """Should prepare X, y arrays from training examples."""
    training_examples = [
        {
            "features": {"genre_match": 0.8, "theme_match": 0.6, "popularity": 0.7},
            "label": 1,
        },
        {
            "features": {"genre_match": 0.3, "theme_match": 0.2, "popularity": 0.4},
            "label": 0,
        },
        {
            "features": {"genre_match": 0.9, "theme_match": 0.8, "popularity": 0.9},
            "label": 1,
        },
    ]

    X, y, feature_names = prepare_training_data(training_examples)

    assert X.shape[0] == 3
    assert X.shape[1] == 3
    assert len(y) == 3
    assert len(feature_names) == 3
    assert "genre_match" in feature_names


def test_prepare_training_data_empty():
    """Should handle empty training data."""
    X, y, feature_names = prepare_training_data([])

    assert X.shape[0] == 0
    assert len(y) == 0
    assert len(feature_names) == 0


def test_train_logistic_ranker():
    """Should train a logistic regression model."""
    training_examples = [
        {"features": {"genre_match": 0.9, "popularity": 0.8}, "label": 1},
        {"features": {"genre_match": 0.8, "popularity": 0.7}, "label": 1},
        {"features": {"genre_match": 0.7, "popularity": 0.6}, "label": 1},
        {"features": {"genre_match": 0.3, "popularity": 0.2}, "label": 0},
        {"features": {"genre_match": 0.2, "popularity": 0.3}, "label": 0},
        {"features": {"genre_match": 0.1, "popularity": 0.1}, "label": 0},
    ]

    model, feature_names, metadata, scaler = train_logistic_ranker(training_examples)

    assert model is not None
    assert len(feature_names) == 2
    assert "n_samples" in metadata
    assert "n_positive" in metadata
    assert "n_negative" in metadata
    assert metadata["n_samples"] == 6
    assert isinstance(scaler, StandardScaler)


def test_train_logistic_ranker_insufficient_data():
    """Should return None if insufficient training data."""
    training_examples = [
        {"features": {"genre_match": 0.9}, "label": 1},
    ]

    model, feature_names, metadata, scaler = train_logistic_ranker(training_examples)

    assert model is None
    assert feature_names == []
    assert metadata["error"] == "insufficient_data"
    assert scaler is None


def test_train_logistic_ranker_single_class():
    """Should return None (and no scaler) when every label is the same."""
    training_examples = [
        {"features": {"genre_match": 0.9, "popularity": 0.8}, "label": 1},
        {"features": {"genre_match": 0.8, "popularity": 0.7}, "label": 1},
        {"features": {"genre_match": 0.7, "popularity": 0.6}, "label": 1},
        {"features": {"genre_match": 0.6, "popularity": 0.5}, "label": 1},
    ]

    model, feature_names, metadata, scaler = train_logistic_ranker(training_examples)

    assert model is None
    assert metadata["error"] == "single_class"
    assert scaler is None


def test_train_logistic_ranker_fits_a_scaler_matching_the_training_distribution():
    """The fitted scaler's mean_ should reflect the actual training data,
    not some default/identity transform — proof scaling genuinely ran."""
    training_examples = [
        {"features": {"genre_match": 100.0, "popularity": 0.8}, "label": 1},
        {"features": {"genre_match": 90.0, "popularity": 0.7}, "label": 1},
        {"features": {"genre_match": 80.0, "popularity": 0.6}, "label": 1},
        {"features": {"genre_match": 10.0, "popularity": 0.2}, "label": 0},
        {"features": {"genre_match": 5.0, "popularity": 0.1}, "label": 0},
        {"features": {"genre_match": 0.0, "popularity": 0.05}, "label": 0},
    ]

    _, feature_names, _, scaler = train_logistic_ranker(training_examples)

    genre_idx = feature_names.index("genre_match")
    expected_mean = np.mean([100.0, 90.0, 80.0, 10.0, 5.0, 0.0])
    assert scaler.mean_[genre_idx] == pytest.approx(expected_mean)


def test_predict_scores():
    """Should predict scores for candidate games."""
    # Train a simple model
    training_examples = [
        {"features": {"genre_match": 0.9, "popularity": 0.8}, "label": 1},
        {"features": {"genre_match": 0.8, "popularity": 0.7}, "label": 1},
        {"features": {"genre_match": 0.7, "popularity": 0.6}, "label": 1},
        {"features": {"genre_match": 0.3, "popularity": 0.2}, "label": 0},
        {"features": {"genre_match": 0.2, "popularity": 0.3}, "label": 0},
        {"features": {"genre_match": 0.1, "popularity": 0.1}, "label": 0},
    ]
    model, feature_names, _, scaler = train_logistic_ranker(training_examples)

    # Predict on new candidates
    candidates = [
        {"game_id": 1, "features": {"genre_match": 0.85, "popularity": 0.75}},
        {"game_id": 2, "features": {"genre_match": 0.25, "popularity": 0.20}},
    ]

    scores = predict_scores(model, feature_names, candidates, scaler=scaler)

    assert len(scores) == 2
    assert scores[0]["game_id"] == 1
    assert scores[1]["game_id"] == 2
    assert scores[0]["learned_score"] > scores[1]["learned_score"]
    assert 0 <= scores[0]["learned_score"] <= 1
    assert 0 <= scores[1]["learned_score"] <= 1


def test_predict_scores_without_a_scaler_uses_raw_features():
    """scaler defaults to None — the legacy on-disk-model code path, which
    must still work (just without scaling), not crash."""
    training_examples = [
        {"features": {"genre_match": 0.9, "popularity": 0.8}, "label": 1},
        {"features": {"genre_match": 0.8, "popularity": 0.7}, "label": 1},
        {"features": {"genre_match": 0.3, "popularity": 0.2}, "label": 0},
        {"features": {"genre_match": 0.2, "popularity": 0.3}, "label": 0},
    ]
    model, feature_names, _, _ = train_logistic_ranker(training_examples)

    candidates = [{"game_id": 1, "features": {"genre_match": 0.85, "popularity": 0.75}}]
    scores = predict_scores(model, feature_names, candidates)

    assert len(scores) == 1
    assert 0 <= scores[0]["learned_score"] <= 1


def test_predict_scores_missing_features():
    """Should handle missing features gracefully (fill with 0)."""
    training_examples = [
        {"features": {"genre_match": 0.9, "popularity": 0.8}, "label": 1},
        {"features": {"genre_match": 0.8, "popularity": 0.7}, "label": 1},
        {"features": {"genre_match": 0.3, "popularity": 0.2}, "label": 0},
        {"features": {"genre_match": 0.2, "popularity": 0.3}, "label": 0},
    ]
    model, feature_names, _, scaler = train_logistic_ranker(training_examples)

    # Candidate missing 'popularity' feature
    candidates = [
        {"game_id": 1, "features": {"genre_match": 0.85}},
    ]

    scores = predict_scores(model, feature_names, candidates, scaler=scaler)

    assert len(scores) == 1
    assert 0 <= scores[0]["learned_score"] <= 1


def test_predict_scores_no_model():
    """Should return empty list if no model provided."""
    candidates = [
        {"game_id": 1, "features": {"genre_match": 0.85}},
    ]

    scores = predict_scores(None, [], candidates)

    assert scores == []


def test_save_and_load_ranker_model(tmp_path):
    """Should save and load model correctly, including its scaler."""
    training_examples = [
        {"features": {"genre_match": 0.9, "popularity": 0.8}, "label": 1},
        {"features": {"genre_match": 0.8, "popularity": 0.7}, "label": 1},
        {"features": {"genre_match": 0.3, "popularity": 0.2}, "label": 0},
        {"features": {"genre_match": 0.2, "popularity": 0.3}, "label": 0},
    ]
    model, feature_names, metadata, scaler = train_logistic_ranker(training_examples)

    # Save
    model_path = tmp_path / "test_ranker.pkl"
    save_ranker_model(model, feature_names, metadata, str(model_path), scaler=scaler)

    # Load
    loaded_model, loaded_features, loaded_metadata, loaded_scaler = load_ranker_model(str(model_path))

    assert loaded_model is not None
    assert loaded_features == feature_names
    assert loaded_metadata["n_samples"] == metadata["n_samples"]
    assert isinstance(loaded_scaler, StandardScaler)
    assert list(loaded_scaler.mean_) == list(scaler.mean_)

    # Verify predictions match — both through the SAME scaler round-tripped
    # through the pickle, not a freshly-fit one.
    candidates = [
        {"game_id": 1, "features": {"genre_match": 0.85, "popularity": 0.75}},
    ]
    original_scores = predict_scores(model, feature_names, candidates, scaler=scaler)
    loaded_scores = predict_scores(loaded_model, loaded_features, candidates, scaler=loaded_scaler)

    assert abs(original_scores[0]["learned_score"] - loaded_scores[0]["learned_score"]) < 0.001


def test_load_ranker_model_without_a_scaler_key_is_a_legacy_model(tmp_path):
    """A model pickled before scaling existed has no "scaler" key at all —
    must load with scaler=None, not KeyError."""
    import pickle

    model_path = tmp_path / "legacy_ranker.pkl"
    with open(model_path, "wb") as f:
        pickle.dump({"model": "not a real model", "feature_names": ["genre_match"], "metadata": {}}, f)

    model, feature_names, metadata, scaler = load_ranker_model(str(model_path))

    assert model == "not a real model"
    assert scaler is None


def test_load_ranker_model_not_found():
    """Should return None if model file not found."""
    model, features, metadata, scaler = load_ranker_model("/nonexistent/path.pkl")

    assert model is None
    assert features == []
    assert metadata == {}
    assert scaler is None
