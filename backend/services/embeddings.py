"""
Semantic embedding service using sentence-transformers.

Model: all-MiniLM-L6-v2
  - 384 dimensions, ~80 MB download (cached after first use)
  - ~20ms per sentence on CPU — fast enough for real-time retrieval
  - Strong semantic similarity for short-to-medium text

Usage:
    from services.embeddings import get_embedder
    embedder = get_embedder()
    vec = embedder.embed("action RPG with tight combat and dark fantasy themes")
"""
import logging
import numpy as np

logger = logging.getLogger(__name__)

_embedder = None
_MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"


def get_embedder():
    """Lazy-load the embedding model (downloaded once, cached in memory)."""
    global _embedder
    if _embedder is None:
        try:
            from sentence_transformers import SentenceTransformer
            logger.info("Loading embedding model %s …", _MODEL_NAME)
            _embedder = SentenceTransformer(_MODEL_NAME)
            logger.info("Embedding model loaded.")
        except Exception as exc:
            logger.error("Failed to load embedding model: %s", exc)
            raise
    return _embedder


def embed_text(text: str) -> np.ndarray:
    """Embed a single string → float32 numpy array (384-dim)."""
    model = get_embedder()
    vec = model.encode(text, convert_to_numpy=True, normalize_embeddings=True)
    return vec.astype(np.float32)


def embed_batch(texts: list[str]) -> np.ndarray:
    """Embed a list of strings → (N, 384) float32 numpy array."""
    model = get_embedder()
    vecs = model.encode(texts, convert_to_numpy=True, normalize_embeddings=True, batch_size=32)
    return vecs.astype(np.float32)


def vec_to_bytes(vec: np.ndarray) -> bytes:
    """Serialise a float32 numpy array to raw bytes for DB storage."""
    return vec.astype(np.float32).tobytes()


def bytes_to_vec(data: bytes) -> np.ndarray:
    """Deserialise raw bytes from DB back to a float32 numpy array."""
    return np.frombuffer(data, dtype=np.float32)


def cosine_sim(a: np.ndarray, b: np.ndarray) -> float:
    """Cosine similarity between two unit-normalised vectors (dot product)."""
    return float(np.dot(a, b))
