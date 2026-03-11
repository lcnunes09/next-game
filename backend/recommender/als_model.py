"""
Alternating Least Squares (ALS) recommender using the `implicit` library.
Treats Steam playtime as implicit feedback signal.
"""
import os
import numpy as np
import scipy.sparse as sp
import joblib
from pathlib import Path
from typing import Optional

from config import get_settings

settings = get_settings()
MODEL_DIR = Path(settings.models_dir)
ALS_MODEL_PATH = MODEL_DIR / "als_model.joblib"
ALS_META_PATH  = MODEL_DIR / "als_meta.joblib"
ALS_MATRIX_PATH = MODEL_DIR / "als_matrix.joblib"   # user-item matrix for inference


def build_user_item_matrix(user_games: list[dict]) -> tuple:
    """
    user_games: [{"user_internal_id": int, "game_internal_id": int, "playtime_minutes": int}]
    Returns: (csr_matrix, unique_users, unique_games)
    """
    unique_users = sorted(set(ug["user_internal_id"] for ug in user_games))
    unique_games = sorted(set(ug["game_internal_id"] for ug in user_games))

    user_idx = {uid: i for i, uid in enumerate(unique_users)}
    game_idx = {gid: i for i, gid in enumerate(unique_games)}

    rows, cols, data = [], [], []
    for ug in user_games:
        rows.append(user_idx[ug["user_internal_id"]])
        cols.append(game_idx[ug["game_internal_id"]])
        data.append(float(np.log1p(ug["playtime_minutes"])))

    matrix = sp.csr_matrix(
        (data, (rows, cols)),
        shape=(len(unique_users), len(unique_games)),
    )
    return matrix, unique_users, unique_games


def train_als(user_games: list[dict]) -> tuple:
    """Train ALS model. Returns (model, meta dict, user_item_matrix)."""
    try:
        import implicit
    except ImportError:
        raise RuntimeError("implicit library not installed")

    matrix, unique_users, unique_games = build_user_item_matrix(user_games)

    model = implicit.als.AlternatingLeastSquares(
        factors=64,
        regularization=0.01,
        iterations=30,
        calculate_training_loss=True,
        random_state=42,
    )
    # implicit expects item-user matrix (transposed)
    model.fit(matrix.T.tocsr())

    meta = {
        "unique_users": unique_users,
        "unique_games": unique_games,
        "user_idx":     {uid: i for i, uid in enumerate(unique_users)},
        "game_idx":     {gid: i for i, gid in enumerate(unique_games)},
        "game_idx_inv": {i: gid for i, gid in enumerate(unique_games)},
    }
    return model, meta, matrix


def save_als_model(model, meta: dict, matrix=None):
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    joblib.dump(model, ALS_MODEL_PATH)
    joblib.dump(meta, ALS_META_PATH)
    if matrix is not None:
        joblib.dump(matrix, ALS_MATRIX_PATH)


def load_als_model() -> tuple:
    if not ALS_MODEL_PATH.exists():
        return None, None, None
    model  = joblib.load(ALS_MODEL_PATH)
    meta   = joblib.load(ALS_META_PATH)
    matrix = joblib.load(ALS_MATRIX_PATH) if ALS_MATRIX_PATH.exists() else None
    return model, meta, matrix


def recommend_als(
    user_internal_id: int,
    n: int = 20,
    filter_already_owned_ids: Optional[set] = None,
) -> list[tuple[int, float]]:
    """Returns list of (game_internal_id, score) sorted by score desc."""
    model, meta, matrix = load_als_model()
    if model is None or matrix is None:
        return []

    user_idx_map = meta["user_idx"]
    if user_internal_id not in user_idx_map:
        return []

    u_idx = user_idx_map[user_internal_id]
    # Pass the full user-item CSR matrix; implicit will extract the row internally
    user_items = matrix.tocsr()

    try:
        recommendations, scores = model.recommend(
            u_idx,
            user_items,
            N=n + len(filter_already_owned_ids or []),
            filter_already_liked_items=True,   # renamed in implicit 0.7.x
        )
    except TypeError:
        # Fallback for older implicit API
        recommendations, scores = model.recommend(
            u_idx,
            user_items,
            N=n + len(filter_already_owned_ids or []),
        )

    results = []
    game_idx_inv = meta["game_idx_inv"]
    for game_matrix_idx, score in zip(recommendations, scores):
        game_internal_id = game_idx_inv.get(int(game_matrix_idx))
        if game_internal_id and (
            filter_already_owned_ids is None
            or game_internal_id not in filter_already_owned_ids
        ):
            results.append((game_internal_id, float(score)))
            if len(results) >= n:
                break

    return results
