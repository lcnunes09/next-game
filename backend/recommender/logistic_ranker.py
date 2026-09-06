"""
Logistic regression baseline ranker (see specs/enhanced-recommendations.md Phase 2).
Learns from implicit feedback signals to rank candidate games.
"""
import logging
import pickle
import numpy as np
from pathlib import Path
from typing import Optional
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler

logger = logging.getLogger(__name__)

MIN_TRAINING_SAMPLES = 4


def prepare_training_data(
    training_examples: list[dict],
) -> tuple[np.ndarray, np.ndarray, list[str]]:
    """
    Prepare X (features) and y (labels) arrays from training examples.
    
    Args:
        training_examples: List of dicts with 'features' dict and 'label' (0 or 1)
    
    Returns:
        X: Feature matrix (n_samples, n_features)
        y: Label array (n_samples,)
        feature_names: Ordered list of feature names
    """
    if not training_examples:
        return np.array([]), np.array([]), []
    
    # Extract feature names (use first example as template)
    feature_names = sorted(training_examples[0]["features"].keys())
    
    # Build feature matrix
    X_list = []
    y_list = []
    
    for example in training_examples:
        features = example["features"]
        # Ensure all features are present (fill missing with 0)
        feature_vector = [features.get(fname, 0.0) for fname in feature_names]
        X_list.append(feature_vector)
        y_list.append(example["label"])
    
    X = np.array(X_list)
    y = np.array(y_list)
    
    return X, y, feature_names


def train_logistic_ranker(
    training_examples: list[dict],
) -> tuple[Optional[LogisticRegression], list[str], dict, Optional[StandardScaler]]:
    """
    Train a logistic regression model on implicit feedback signals.

    Args:
        training_examples: List of dicts with 'features' and 'label'

    Returns:
        model: Trained LogisticRegression model (or None if insufficient data)
        feature_names: Ordered list of feature names
        metadata: Dict with training stats
        scaler: Fitted StandardScaler the model was trained against (or None
            alongside a None model) — predict_scores must transform through
            the SAME scaler at inference, not a freshly-fit one.
    """
    if len(training_examples) < MIN_TRAINING_SAMPLES:
        logger.warning(
            "Insufficient training data: %d samples (min %d)",
            len(training_examples),
            MIN_TRAINING_SAMPLES,
        )
        return None, [], {"error": "insufficient_data", "n_samples": len(training_examples)}, None

    X, y, feature_names = prepare_training_data(training_examples)

    # Check class balance
    n_positive = int(np.sum(y))
    n_negative = len(y) - n_positive

    if n_positive == 0 or n_negative == 0:
        logger.warning("Training data has only one class: pos=%d neg=%d", n_positive, n_negative)
        return None, [], {
            "error": "single_class",
            "n_samples": len(y),
            "n_positive": n_positive,
            "n_negative": n_negative,
        }, None

    # Features mix wildly different scales (e.g. igdb_rating ~0-100 vs a
    # 0/1 flag like liked_same_dev) — LogisticRegression's L2 penalty
    # implicitly shrinks large-scale features harder, so without this the
    # regularization strength was never actually comparable across
    # features. Fit only on the training split; predict_scores must reuse
    # this exact scaler, never fit a fresh one on inference-time candidates.
    scaler = StandardScaler()
    X_scaled = scaler.fit_transform(X)

    # L2 regularization: sklearn ≥1.8 deprecates penalty="l2"; use l1_ratio=0 instead.
    model = LogisticRegression(
        C=1.0,
        l1_ratio=0,
        max_iter=1000,
        random_state=42,
        solver="lbfgs",
    )

    model.fit(X_scaled, y)

    metadata = {
        "n_samples": len(y),
        "n_positive": n_positive,
        "n_negative": n_negative,
        "n_features": len(feature_names),
        "feature_names": feature_names,
    }

    logger.info(
        "Trained logistic ranker: %d samples (%d pos, %d neg), %d features",
        len(y), n_positive, n_negative, len(feature_names),
    )

    return model, feature_names, metadata, scaler


def predict_scores(
    model: Optional[LogisticRegression],
    feature_names: list[str],
    candidates: list[dict],
    scaler: Optional[StandardScaler] = None,
) -> list[dict]:
    """
    Predict learned scores for candidate games.

    Args:
        model: Trained LogisticRegression model
        feature_names: Ordered list of feature names
        candidates: List of dicts with 'game_id' and 'features' dict
        scaler: The StandardScaler train_logistic_ranker fit the model
            against — must transform through this SAME scaler, not a fresh
            one, or the model sees a different feature distribution than it
            was trained on. None only for a legacy on-disk model saved
            before scaling existed; raw (unscaled) features then, matching
            how that model was actually trained.

    Returns:
        List of dicts with 'game_id' and 'learned_score' (probability of positive class)
    """
    if model is None or not candidates:
        return []

    # Build feature matrix
    X_list = []
    for candidate in candidates:
        features = candidate["features"]
        feature_vector = [features.get(fname, 0.0) for fname in feature_names]
        X_list.append(feature_vector)

    X = np.array(X_list)
    if scaler is not None:
        X = scaler.transform(X)

    # Predict probabilities (use positive class probability as score)
    probas = model.predict_proba(X)
    positive_class_idx = 1
    scores = probas[:, positive_class_idx]
    
    # Build result
    results = []
    for i, candidate in enumerate(candidates):
        results.append({
            "game_id": candidate["game_id"],
            "learned_score": round(float(scores[i]), 4),
        })
    
    return results


def save_ranker_model(
    model: LogisticRegression,
    feature_names: list[str],
    metadata: dict,
    path: str,
    scaler: Optional[StandardScaler] = None,
):
    """
    Save trained ranker model to disk.

    Args:
        model: Trained model
        feature_names: Ordered list of feature names
        metadata: Training metadata
        path: File path to save to
        scaler: The StandardScaler the model was trained against — bundled
            in the same pickle so load_ranker_model always hands back a
            model and its own matching scaler together, never a mismatched
            pair.
    """
    Path(path).parent.mkdir(parents=True, exist_ok=True)

    payload = {
        "model": model,
        "feature_names": feature_names,
        "metadata": metadata,
        "scaler": scaler,
    }

    with open(path, "wb") as f:
        pickle.dump(payload, f)

    logger.info("Saved ranker model to %s", path)


def load_ranker_model(
    path: str,
) -> tuple[Optional[LogisticRegression], list[str], dict, Optional[StandardScaler]]:
    """
    Load trained ranker model from disk.

    Args:
        path: File path to load from

    Returns:
        model: Loaded model (or None if not found)
        feature_names: Ordered list of feature names
        metadata: Training metadata
        scaler: The model's matching StandardScaler — None for a legacy
            on-disk model saved before scaling existed (payload.get, not
            payload[], since that file's pickle has no "scaler" key at all).
    """
    if not Path(path).exists():
        logger.warning("Ranker model not found at %s", path)
        return None, [], {}, None

    with open(path, "rb") as f:
        payload = pickle.load(f)

    model = payload["model"]
    feature_names = payload["feature_names"]
    metadata = payload["metadata"]
    scaler = payload.get("scaler")

    logger.info("Loaded ranker model from %s", path)

    return model, feature_names, metadata, scaler
