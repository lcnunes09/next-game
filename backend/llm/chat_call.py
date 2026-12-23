"""A handle that can stop a chat request while the model is still working.

Closing an HTTP client does not interrupt a request that is waiting on a
reply, and Ollama keeps generating for as long as the connection stays open.
So a chat request is given a transport that remembers the sockets it opened,
and `cancel()` shuts them down. Ollama notices the dropped connection and
stops, which frees the single model for the next question.
"""
from __future__ import annotations

import socket
import threading

import httpcore
import httpx


class _TrackingBackend(httpcore.SyncBackend):
    """The normal network backend, plus a list of the sockets it opened."""

    def __init__(self, call: "ChatCall"):
        super().__init__()
        self._call = call

    def connect_tcp(self, *args, **kwargs):
        if self._call.cancelled:
            raise httpcore.ConnectError("the request was cancelled before it connected")
        stream = super().connect_tcp(*args, **kwargs)
        sock = stream.get_extra_info("socket")
        if sock is not None:
            self._call._remember(sock)
        return stream


class ChatCall:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._cancelled = threading.Event()
        self._sockets: list[socket.socket] = []

    @property
    def cancelled(self) -> bool:
        return self._cancelled.is_set()

    def transport(self) -> httpx.HTTPTransport:
        """A transport for this one request. The backend swap touches a private
        attribute of httpcore's pool, which is why tests/unit/llm/test_chat_call.py
        proves a real request is interrupted."""
        transport = httpx.HTTPTransport()
        transport._pool._network_backend = _TrackingBackend(self)  # type: ignore[attr-defined]
        return transport

    def cancel(self) -> None:
        with self._lock:
            self._cancelled.set()
            sockets, self._sockets = self._sockets, []
        for sock in sockets:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass  # already closed

    def _remember(self, sock: socket.socket) -> None:
        with self._lock:
            self._sockets.append(sock)
        if self.cancelled:  # cancelled while connecting
            self.cancel()
