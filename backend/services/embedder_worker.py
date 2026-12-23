"""
The child process that holds the embedding model (specs/model-lifecycle.md).

`embedder_service` starts this module on the first request and stops it after
a quiet period. It exists as a separate process because PyTorch keeps its
runtime memory for as long as the process lives, so ending the process is the
only way to give that memory back.

Protocol: one JSON object per line, in both directions, over stdin/stdout.
  1. The worker loads the model, then writes `{"ready": true}`. If the model
     cannot load it writes `{"error": "<how to fix it>"}` and exits non-zero.
  2. For each `{"texts": [...]}` it answers `{"count", "dim", "vectors"}`,
     where `vectors` is the float32 matrix as base64, or `{"error": "..."}`.
  3. It exits when its input closes.
"""
import base64
import json
import os
import sys


def _write(stdout, payload: dict) -> None:
    stdout.write(json.dumps(payload) + "\n")
    stdout.flush()


def _encode(vectors) -> dict:
    import numpy as np

    arr = np.ascontiguousarray(vectors, dtype=np.float32)
    return {
        "count": int(arr.shape[0]),
        "dim": int(arr.shape[1]) if arr.ndim == 2 else 0,
        "vectors": base64.b64encode(arr.tobytes()).decode("ascii"),
    }


def serve(stdin, stdout, embed) -> int:
    """Answer requests from `stdin` until it closes. `embed(texts)` -> 2D array."""
    _write(stdout, {"ready": True})
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            texts = json.loads(line)["texts"]
            _write(stdout, _encode(embed(texts)))
        except Exception as exc:
            _write(stdout, {"error": f"{type(exc).__name__}: {exc}"})
    return 0


def main() -> int:
    # The protocol owns the real stdout. Anything a library prints goes to
    # stderr instead, so it can never corrupt a reply.
    protocol_out = os.fdopen(os.dup(1), "w")
    os.dup2(2, 1)
    sys.stdout = sys.stderr

    # This process is the one place the model lives: never talk to a service.
    os.environ.pop("EMBEDDER_URL", None)
    from services import embeddings

    try:
        embeddings.get_embedder()
    except Exception as exc:
        _write(protocol_out, {"error": str(exc)})
        return 1
    return serve(sys.stdin, protocol_out, embed=embeddings.embed_batch)


if __name__ == "__main__":
    sys.exit(main())
