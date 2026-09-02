"""
Content-based recommender using TF-IDF on IGDB genre/theme/mode tags.
Computes cosine similarity between games.
"""
import numpy as np
import joblib
import scipy.sparse as sp
from pathlib import Path
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
from typing import Optional

from config import get_settings

settings = get_settings()
MODEL_DIR = Path(settings.models_dir)
CONTENT_MODEL_PATH = MODEL_DIR / "content_vectorizer.joblib"
CONTENT_MATRIX_PATH = MODEL_DIR / "content_matrix.joblib"
CONTENT_META_PATH = MODEL_DIR / "content_meta.joblib"


def build_game_feature_string(game: dict) -> str:
    """Combine genres, themes, modes, community tags, developer into a single string for TF-IDF."""
    parts = []
    for g in game.get("genres") or []:
        parts.extend([g.replace(" ", "_")] * 3)  # weight genres higher
    for t in game.get("themes") or []:
        parts.extend([t.replace(" ", "_")] * 2)
    # Community tags ("Souls-like", "Roguelike", "Difficult") carry real
    # mechanic/difficulty signal that genres/themes alone don't — weighted
    # like themes, specific enough to matter without drowning out genre.
    for tag in game.get("steam_tags") or []:
        parts.extend([tag.replace(" ", "_")] * 2)
    for m in game.get("game_modes") or []:
        parts.append(m.replace(" ", "_"))
    if game.get("developer"):
        parts.append(game["developer"].replace(" ", "_"))
    return " ".join(parts) if parts else "unknown"


def train_content_model(games: list[dict]) -> tuple:
    """
    games: list of {"id": int, "steam_appid": int, "genres": [], "themes": [], ...}
    Returns: (vectorizer, tfidf_matrix, meta)
    """
    game_ids = [g["id"] for g in games]
    feature_strings = [build_game_feature_string(g) for g in games]

    vectorizer = TfidfVectorizer(
        analyzer="word",
        ngram_range=(1, 1),
        min_df=1,
        sublinear_tf=True,
    )
    tfidf_matrix = vectorizer.fit_transform(feature_strings)

    meta = {
        "game_ids": game_ids,
        "game_id_idx": {gid: i for i, gid in enumerate(game_ids)},
        "idx_to_game_id": {i: gid for i, gid in enumerate(game_ids)},
    }
    return vectorizer, tfidf_matrix, meta


def save_content_model(vectorizer, tfidf_matrix, meta: dict):
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    joblib.dump(vectorizer, CONTENT_MODEL_PATH)
    joblib.dump(tfidf_matrix, CONTENT_MATRIX_PATH)
    joblib.dump(meta, CONTENT_META_PATH)
    _loaded_content_model.clear()


# One-entry cache keyed on the three files' (path, mtime_ns, size) — the
# same trained model was being un-pickled once PER CALL. Confirmed live:
# the Continue Playing lane calls similarity_scores_for_ids once per
# candidate (a self-excluded seed set each time), so a 100-game pool
# loaded the model 101 times — 3.2s of a 3.9s request. Keyed on the
# current module-level paths (tests monkeypatch them per test) and on the
# files' own identity, so a retrain/save or a swapped model dir is picked
# up on the next call, never served stale.
_loaded_content_model: dict = {}


def _content_model_key() -> tuple:
    key = []
    for path in (CONTENT_MODEL_PATH, CONTENT_MATRIX_PATH, CONTENT_META_PATH):
        st = path.stat()
        key.append((str(path), st.st_mtime_ns, st.st_size))
    return tuple(key)


def load_content_model() -> tuple:
    if not CONTENT_MODEL_PATH.exists():
        return None, None, None
    try:
        key = _content_model_key()
    except OSError:
        return None, None, None
    cached = _loaded_content_model.get("entry")
    if cached is not None and cached[0] == key:
        return cached[1]
    vectorizer = joblib.load(CONTENT_MODEL_PATH)
    tfidf_matrix = joblib.load(CONTENT_MATRIX_PATH)
    meta = joblib.load(CONTENT_META_PATH)
    loaded = (vectorizer, tfidf_matrix, meta)
    _loaded_content_model["entry"] = (key, loaded)
    return loaded


def _weighted_taste_profile(tfidf_matrix, valid_indices: list[int], valid_ids: list[int], weights: Optional[dict[int, float]]):
    """
    Mean of the given TF-IDF rows — weighted by `weights` (game_id -> weight)
    when given, else the plain unweighted mean this always used to be.
    Weighting lets one strongly-loved seed outweigh many weakly-played
    ones instead of diluting the taste profile toward the catalog average.
    """
    liked_vectors = tfidf_matrix[valid_indices]
    if weights is None:
        if sp.issparse(liked_vectors):
            return np.asarray(liked_vectors.mean(axis=0))
        return np.mean(liked_vectors, axis=0, keepdims=True)

    w = np.array([weights.get(gid, 1.0) for gid in valid_ids], dtype=float)
    if w.sum() <= 0:
        w = np.ones_like(w)  # Defensive — every real weight is positive; never divide by zero.
    if sp.issparse(liked_vectors):
        weighted_sum = liked_vectors.multiply(w[:, np.newaxis]).sum(axis=0)
        return np.asarray(weighted_sum) / w.sum()
    return np.average(liked_vectors, axis=0, weights=w).reshape(1, -1)


def recommend_content(
    liked_game_internal_ids: list[int],
    n: int = 20,
    exclude_ids: Optional[set] = None,
    include_only_ids: Optional[set] = None,
    weights: Optional[dict[int, float]] = None,
) -> list[tuple[int, float]]:
    """
    Returns list of (game_internal_id, score) based on similarity to liked games.

    `weights` (game_id -> weight, e.g. an implicit taste-strength score):
    when given, the taste profile is a weighted mean instead of a plain
    one. Optional and additive — omitting it preserves the exact prior
    behavior.
    """
    vectorizer, tfidf_matrix, meta = load_content_model()
    if vectorizer is None:
        return []

    game_id_idx = meta["game_id_idx"]

    valid_ids = [gid for gid in liked_game_internal_ids if gid in game_id_idx]
    valid_indices = [game_id_idx[gid] for gid in valid_ids]
    if not valid_indices:
        return []

    taste_profile = _weighted_taste_profile(tfidf_matrix, valid_indices, valid_ids, weights)

    sims = cosine_similarity(taste_profile, tfidf_matrix).flatten()

    # Sort by similarity descending
    sorted_indices = np.argsort(sims)[::-1]
    idx_to_game_id = meta["idx_to_game_id"]

    results = []
    for idx in sorted_indices:
        gid = idx_to_game_id.get(int(idx))
        if gid is None:
            continue
        if exclude_ids and gid in exclude_ids:
            continue
        if include_only_ids is not None and gid not in include_only_ids:
            continue
        if gid in liked_game_internal_ids:
            continue
        results.append((gid, float(sims[idx])))
        if len(results) >= n:
            break

    return results


def most_similar_seed_games(
    candidate_game_internal_id: int,
    seed_game_internal_ids: list[int],
    top_n: int = 2,
) -> list[tuple[int, float]]:
    """
    Which specific seed games this one candidate is most like — pairwise
    similarity against each seed individually, not against the averaged
    taste profile recommend_content scores against. Used to ground an
    explanation in the actual reason a game was picked (this game, because
    of that specific favorite) rather than a fixed reference list repeated
    for every recommendation.
    """
    vectorizer, tfidf_matrix, meta = load_content_model()
    if vectorizer is None:
        return []

    game_id_idx = meta["game_id_idx"]
    if candidate_game_internal_id not in game_id_idx:
        return []
    candidate_idx = game_id_idx[candidate_game_internal_id]

    valid_seed_ids = [
        sid for sid in seed_game_internal_ids
        if sid in game_id_idx and sid != candidate_game_internal_id
    ]
    if not valid_seed_ids:
        return []
    seed_indices = [game_id_idx[sid] for sid in valid_seed_ids]

    sims = cosine_similarity(tfidf_matrix[candidate_idx], tfidf_matrix[seed_indices]).flatten()
    ranked = sorted(zip(valid_seed_ids, sims), key=lambda pair: pair[1], reverse=True)
    return [(sid, float(sim)) for sid, sim in ranked[:top_n]]


def batch_best_seed_similarity(
    candidate_game_ids: list[int],
    seed_game_ids: list[int],
) -> dict[int, tuple[int, float]]:
    """
    For each candidate, the single seed it's most TF-IDF-similar to (and
    that similarity) — one batched candidate×seed cosine-similarity
    matrix rather than most_similar_seed_games called once per candidate,
    so this stays cheap even at SCORING_POOL_SIZE candidates × up to
    MAX_SEED_GAMES seeds. Lets ranking give credit for "one strongly
    similar game you loved" without diluting through the averaged taste
    profile — see hybrid.py's own use of this for why.
    """
    vectorizer, tfidf_matrix, meta = load_content_model()
    if vectorizer is None:
        return {}

    game_id_idx = meta["game_id_idx"]
    valid_candidate_ids = [gid for gid in candidate_game_ids if gid in game_id_idx]
    valid_seed_ids = [gid for gid in seed_game_ids if gid in game_id_idx]
    if not valid_candidate_ids or not valid_seed_ids:
        return {}

    candidate_indices = [game_id_idx[gid] for gid in valid_candidate_ids]
    seed_indices = [game_id_idx[gid] for gid in valid_seed_ids]
    sims = cosine_similarity(tfidf_matrix[candidate_indices], tfidf_matrix[seed_indices])

    result: dict[int, tuple[int, float]] = {}
    for i, candidate_id in enumerate(valid_candidate_ids):
        best_j = int(np.argmax(sims[i]))
        result[candidate_id] = (valid_seed_ids[best_j], float(sims[i][best_j]))
    return result


def similarity_scores_for_ids(
    liked_game_internal_ids: list[int],
    target_game_ids: list[int],
    weights: Optional[dict[int, float]] = None,
) -> dict[int, float]:
    """
    Cosine similarity of the taste profile (mean TF-IDF of liked games) to each
    target game row in the content model. Targets not present in the model are omitted.

    `weights` — see recommend_content's own docstring; same optional,
    additive weighted-mean behavior.
    """
    vectorizer, tfidf_matrix, meta = load_content_model()
    if vectorizer is None or not target_game_ids:
        return {}

    game_id_idx = meta["game_id_idx"]
    valid_ids = [gid for gid in liked_game_internal_ids if gid in game_id_idx]
    valid_indices = [game_id_idx[gid] for gid in valid_ids]
    if not valid_indices:
        return {}

    taste_profile = _weighted_taste_profile(tfidf_matrix, valid_indices, valid_ids, weights)

    sims = cosine_similarity(taste_profile, tfidf_matrix).flatten()

    out: dict[int, float] = {}
    for gid in target_game_ids:
        if gid not in game_id_idx:
            continue
        idx = game_id_idx[gid]
        out[gid] = float(sims[idx])
    return out
