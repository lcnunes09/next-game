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


def load_content_model() -> tuple:
    if not CONTENT_MODEL_PATH.exists():
        return None, None, None
    vectorizer = joblib.load(CONTENT_MODEL_PATH)
    tfidf_matrix = joblib.load(CONTENT_MATRIX_PATH)
    meta = joblib.load(CONTENT_META_PATH)
    return vectorizer, tfidf_matrix, meta


def recommend_content(
    liked_game_internal_ids: list[int],
    n: int = 20,
    exclude_ids: Optional[set] = None,
    include_only_ids: Optional[set] = None,
) -> list[tuple[int, float]]:
    """
    Returns list of (game_internal_id, score) based on similarity to liked games.
    """
    vectorizer, tfidf_matrix, meta = load_content_model()
    if vectorizer is None:
        return []

    game_id_idx = meta["game_id_idx"]

    valid_indices = [game_id_idx[gid] for gid in liked_game_internal_ids if gid in game_id_idx]
    if not valid_indices:
        return []

    # Average the liked game vectors to get a taste profile
    liked_vectors = tfidf_matrix[valid_indices]
    if sp.issparse(liked_vectors):
        taste_profile = np.asarray(liked_vectors.mean(axis=0))
    else:
        taste_profile = np.mean(liked_vectors, axis=0, keepdims=True)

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


def similarity_scores_for_ids(
    liked_game_internal_ids: list[int],
    target_game_ids: list[int],
) -> dict[int, float]:
    """
    Cosine similarity of the taste profile (mean TF-IDF of liked games) to each
    target game row in the content model. Targets not present in the model are omitted.
    """
    vectorizer, tfidf_matrix, meta = load_content_model()
    if vectorizer is None or not target_game_ids:
        return {}

    game_id_idx = meta["game_id_idx"]
    valid_indices = [game_id_idx[gid] for gid in liked_game_internal_ids if gid in game_id_idx]
    if not valid_indices:
        return {}

    liked_vectors = tfidf_matrix[valid_indices]
    if sp.issparse(liked_vectors):
        taste_profile = np.asarray(liked_vectors.mean(axis=0))
    else:
        taste_profile = np.mean(liked_vectors, axis=0, keepdims=True)

    sims = cosine_similarity(taste_profile, tfidf_matrix).flatten()

    out: dict[int, float] = {}
    for gid in target_game_ids:
        if gid not in game_id_idx:
            continue
        idx = game_id_idx[gid]
        out[gid] = float(sims[idx])
    return out
