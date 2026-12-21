"""
Embedding service: one small web process that owns the embedding model for
every backend and Celery process (specs/model-lifecycle.md, Phase 3).

The web process itself never imports PyTorch. It starts `embedder_worker` as a
child process when the first request arrives and stops that child after
`EMBEDDER_IDLE_SECONDS` without use, which returns all of the model's memory.
The next request after that starts a fresh child, so it is slower once.

Run with exactly one uvicorn worker: a second one would start a second child.
`/health` answers without ever starting the model. `/embed` needs the same
shared key (`API_SECRET_KEY`) as the rest of the app; the service is also not
published outside the Compose network.
"""
import hmac
import json
import logging
import os
import subprocess
import sys
import threading
import time
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

logger = logging.getLogger("services.embedder_service")

MAX_TEXTS = 512
MAX_TEXT_CHARS = 20_000
DEFAULT_IDLE_SECONDS = 600
DEFAULT_READY_TIMEOUT = 180
DEFAULT_REQUEST_TIMEOUT = 120
_WORKER_COMMAND = [sys.executable, "-m", "services.embedder_worker"]


class EmbedderUnavailable(RuntimeError):
    """The model child could not start or answer; the message says why."""


class EmbedderProcess:
    """Owns the model child: starts it on demand, serialises use, stops it when idle."""

    def __init__(
        self,
        command: list[str] | None = None,
        idle_seconds: float = DEFAULT_IDLE_SECONDS,
        ready_timeout: float = DEFAULT_READY_TIMEOUT,
        request_timeout: float = DEFAULT_REQUEST_TIMEOUT,
        clock=time.monotonic,
    ):
        self._command = command or _WORKER_COMMAND
        self._idle_seconds = idle_seconds
        self._ready_timeout = ready_timeout
        self._request_timeout = request_timeout
        self._clock = clock
        self._lock = threading.Lock()
        self._child: subprocess.Popen | None = None
        self._last_used = 0.0

    @property
    def idle_seconds(self) -> float:
        return self._idle_seconds

    @property
    def pid(self) -> int | None:
        return self._child.pid if self.is_running() else None

    def is_running(self) -> bool:
        return self._child is not None and self._child.poll() is None

    def embed(self, texts: list[str]) -> dict:
        """Return the worker's reply (`count`, `dim`, `vectors`) for `texts`."""
        with self._lock:
            for attempt in (1, 2):
                self._ensure_started()
                try:
                    reply = self._ask({"texts": texts})
                except _ChildGone:
                    # A child that died between requests is replaced once;
                    # a second death in a row is a real failure.
                    self._discard()
                    if attempt == 2:
                        raise EmbedderUnavailable("The embedding worker stopped while answering.")
                    continue
                self._last_used = self._clock()
                if "error" in reply:
                    raise EmbedderUnavailable(reply["error"])
                return reply
        raise EmbedderUnavailable("The embedding worker did not answer.")  # pragma: no cover

    def reap(self) -> bool:
        """Stop the child if it has been idle long enough. True if it stopped."""
        if not self._lock.acquire(blocking=False):
            return False  # a request is in flight, so it is not idle
        try:
            if not self.is_running():
                return False
            if self._clock() - self._last_used < self._idle_seconds:
                return False
            logger.info("Embedding model idle for %ss; stopping its process.", int(self._idle_seconds))
            self._discard()
            return True
        finally:
            self._lock.release()

    def stop(self) -> None:
        with self._lock:
            self._discard()

    def _ensure_started(self) -> None:
        if self.is_running():
            return
        self._discard()
        env = {k: v for k, v in os.environ.items() if k != "EMBEDDER_URL"}
        logger.info("Starting the embedding model process.")
        self._child = subprocess.Popen(
            self._command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
            bufsize=1,
            env=env,
        )
        try:
            first = self._read_line(self._ready_timeout)
        except _ChildGone:
            code = self._child.poll()
            self._discard()
            raise EmbedderUnavailable(
                f"The embedding worker exited during start (exit code {code}). See the embedder logs."
            ) from None
        except _ChildTimeout:
            self._discard()
            raise EmbedderUnavailable(
                f"The embedding worker did not become ready within {int(self._ready_timeout)}s."
            ) from None
        if first.get("ready") is not True:
            self._discard()
            raise EmbedderUnavailable(first.get("error") or "The embedding worker failed to start.")
        self._last_used = self._clock()

    def _ask(self, request: dict) -> dict:
        try:
            self._child.stdin.write(json.dumps(request) + "\n")
            self._child.stdin.flush()
        except (BrokenPipeError, OSError):
            raise _ChildGone() from None
        try:
            return self._read_line(self._request_timeout)
        except _ChildTimeout:
            self._discard()
            raise EmbedderUnavailable(
                f"The embedding worker did not answer within {int(self._request_timeout)}s."
            ) from None

    def _read_line(self, timeout: float) -> dict:
        """Read one reply; a watchdog kills the child so a hang cannot block forever."""
        timed_out = threading.Event()

        def expire() -> None:
            timed_out.set()
            self._child.kill()

        watchdog = threading.Timer(timeout, expire)
        watchdog.start()
        try:
            line = self._child.stdout.readline()
        finally:
            watchdog.cancel()
        if timed_out.is_set():
            raise _ChildTimeout()
        if not line:
            raise _ChildGone()
        try:
            return json.loads(line)
        except json.JSONDecodeError:
            raise _ChildGone() from None

    def _discard(self) -> None:
        """End the child (closing its input asks it to exit) and wait for it."""
        child, self._child = self._child, None
        if child is None:
            return
        for stream in (child.stdin, child.stdout):
            try:
                stream.close()
            except OSError:
                pass
        try:
            child.wait(timeout=5)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()


class _ChildGone(Exception):
    pass


class _ChildTimeout(Exception):
    pass


class EmbedRequest(BaseModel):
    texts: list[str] = Field(..., max_length=MAX_TEXTS)


def create_app(process: EmbedderProcess | None = None) -> FastAPI:
    proc = process or EmbedderProcess(
        idle_seconds=float(os.environ.get("EMBEDDER_IDLE_SECONDS", DEFAULT_IDLE_SECONDS)),
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if not os.environ.get("API_SECRET_KEY"):
            raise RuntimeError("API_SECRET_KEY is not set; the embedding service needs the shared key.")
        stop = threading.Event()
        interval = max(1.0, min(30.0, proc.idle_seconds / 2))

        def reaper() -> None:
            while not stop.wait(interval):
                proc.reap()

        thread = threading.Thread(target=reaper, name="embedder-reaper", daemon=True)
        thread.start()
        try:
            yield
        finally:
            stop.set()
            proc.stop()

    app = FastAPI(title="NextGame embedding service", lifespan=lifespan)

    def require_key(authorization: str | None = Header(default=None)) -> None:
        expected = os.environ.get("API_SECRET_KEY", "")
        given = (authorization or "").removeprefix("Bearer ").strip()
        if not expected or not hmac.compare_digest(given.encode(), expected.encode()):
            raise HTTPException(status_code=401, detail="Invalid or missing key")

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok", "model": "loaded" if proc.is_running() else "idle"}

    @app.post("/embed", dependencies=[Depends(require_key)])
    def embed(body: EmbedRequest) -> dict:
        if any(len(t) > MAX_TEXT_CHARS for t in body.texts):
            raise HTTPException(status_code=422, detail=f"Each text must be at most {MAX_TEXT_CHARS} characters.")
        try:
            return proc.embed(body.texts)
        except EmbedderUnavailable as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    return app


app = create_app()
