"""Cancelling a chat request in flight (specs/grounded-chat.md, long and slow
threads): Stop must free the model, not only the browser, or the next question
waits behind an answer nobody will read."""
import http.server
import threading
import time
from unittest.mock import MagicMock, patch

import httpx
import pytest

from llm.chat_call import ChatCall
from llm.ollama_client import ChatCancelled, ChatModelError, chat


@pytest.fixture
def slow_server():
    """A local server that takes 5 seconds to answer, like a busy model."""
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            time.sleep(5)
            try:
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"{}")
            except OSError:
                pass

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


class TestChatCall:
    def test_cancel_interrupts_a_request_that_is_waiting_for_the_model(self, slow_server):
        call = ChatCall()
        client = httpx.Client(transport=call.transport(), timeout=90)
        threading.Timer(0.3, call.cancel).start()
        started = time.monotonic()

        with pytest.raises(httpx.HTTPError):
            client.post(slow_server + "/api/chat")

        assert time.monotonic() - started < 2.5
        assert call.cancelled

    def test_a_call_cancelled_before_it_connects_never_reaches_the_model(self, slow_server):
        call = ChatCall()
        call.cancel()
        client = httpx.Client(transport=call.transport(), timeout=90)
        started = time.monotonic()
        with pytest.raises(httpx.HTTPError):
            client.post(slow_server + "/api/chat")
        assert time.monotonic() - started < 1.0

    def test_cancelling_twice_or_with_nothing_connected_is_harmless(self):
        call = ChatCall()
        call.cancel()
        call.cancel()
        assert call.cancelled


def _failing_client(error: BaseException) -> MagicMock:
    client = MagicMock()
    client.chat.side_effect = error
    return client


class TestChatCancellation:
    def test_stop_wins_over_a_dead_model(self):
        """The model dies while the player presses Stop: the turn is a stop,
        not an outage, so no 'can't reach the assistant' follows it."""
        call = ChatCall()
        call.cancel()
        with patch("llm.ollama_client._get_client", return_value=_failing_client(ConnectionError("gone"))), \
             patch("llm.ollama_client._resolve_model", return_value="m"):
            with pytest.raises(ChatCancelled):
                chat("hi", call=call)

    def test_a_dead_model_without_stop_is_still_an_outage(self):
        with patch("llm.ollama_client._get_client", return_value=_failing_client(ConnectionError("gone"))), \
             patch("llm.ollama_client._resolve_model", return_value="m"):
            with pytest.raises(ChatModelError):
                chat("hi", call=ChatCall())

    def test_asking_again_right_after_stop_gets_an_answer(self):
        stopped = ChatCall()
        stopped.cancel()
        ok = MagicMock()
        ok.chat.return_value = {"message": {"content": "Fine."}, "done_reason": "stop"}
        with patch("llm.ollama_client._get_client", return_value=_failing_client(OSError("closed"))), \
             patch("llm.ollama_client._resolve_model", return_value="m"):
            with pytest.raises(ChatCancelled):
                chat("first", call=stopped)
        with patch("llm.ollama_client._get_client", return_value=ok), \
             patch("llm.ollama_client._resolve_model", return_value="m"):
            assert chat("second", call=ChatCall()) == "Fine."
