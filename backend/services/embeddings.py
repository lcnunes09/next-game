"""
Semantic embedding service using sentence-transformers.

Model: all-MiniLM-L6-v2
  - 384 dimensions, ~80 MB download (cached after first use)
  - ~20ms per sentence on CPU — fast enough for real-time retrieval
  - Strong semantic similarity for short-to-medium text

Offline by design (specs/model-lifecycle.md, Phase 1):
  - The Docker build downloads the model into the image by running this file
    with `--download`. That is the only code path allowed to reach the
    Hugging Face Hub.
  - At runtime the model always loads with local_files_only=True, so a slow
    or missing network can never stall startup.

Usage:
    from services.embeddings import get_embedder
    embedder = get_embedder()
    vec = embedder.embed("action RPG with tight combat and dark fantasy themes")
"""
import logging
import numpy as np

logger = logging.getLogger(__name__)

_embedder = None
MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"

# The single command that fixes a missing model, named in the error below.
_REBUILD_HINT = "docker compose build backend"


class EmbeddingModelUnavailable(RuntimeError):
    """The model files are not on disk and runtime downloads are disabled.

    A RuntimeError subclass so callers that already catch broad errors keep
    their graceful fallbacks, while the message tells a human how to fix it.
    """


def is_loaded() -> bool:
    """Whether this process already holds the model in memory."""
    return _embedder is not None


def get_embedder():
    """Return the process-wide model, loading it from local files on first use."""
    global _embedder
    if _embedder is None:
        from sentence_transformers import SentenceTransformer
        logger.info("Loading embedding model %s from local files…", MODEL_NAME)
        try:
            _embedder = SentenceTransformer(MODEL_NAME, local_files_only=True)
        except OSError as exc:
            # huggingface_hub/transformers report "not in the local cache" as
            # OSError subclasses (FileNotFoundError, LocalEntryNotFoundError).
            raise EmbeddingModelUnavailable(
                f"Embedding model {MODEL_NAME} is not in the local model cache "
                f"and runtime downloads are disabled. Rebuild the image so the "
                f"model is baked in: `{_REBUILD_HINT}`. Outside Docker, run "
                f"`python services/embeddings.py --download` once."
            ) from exc
        logger.info("Embedding model loaded.")
    return _embedder


def download_model() -> None:
    """Fetch the model into the Hugging Face cache (build time only).

    Deliberately does not touch the runtime singleton: the build and the app
    are different processes, and keeping them apart here means a successful
    download can never hide a broken offline load in tests.
    """
    from sentence_transformers import SentenceTransformer
    logger.info("Downloading embedding model %s …", MODEL_NAME)
    SentenceTransformer(MODEL_NAME, local_files_only=False)
    logger.info("Embedding model downloaded.")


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


if __name__ == "__main__":  # pragma: no cover - exercised by the Docker build
    import sys

    if sys.argv[1:] != ["--download"]:
        sys.exit("usage: python embeddings.py --download")
    logging.basicConfig(level=logging.INFO)
    download_model()
