"""
The cross-process feedback/interaction counter that fires an earlier
retrain once real signal has accumulated.

Against `fakeredis` with real Lua support (`lupa`), same as
test_rate_limiter.py — the point is the increment/threshold-check/reset
Lua script's atomicity, not a hand-transcribed Python re-implementation of
it.
"""
import pytest

pytest.importorskip("lupa")
import fakeredis  # noqa: E402

from services import retrain_trigger as rt  # noqa: E402


@pytest.fixture
def fake_server():
    return fakeredis.FakeServer()


@pytest.fixture
def fake_client(fake_server, monkeypatch):
    client = fakeredis.FakeStrictRedis(server=fake_server)
    monkeypatch.setattr(rt, "safe_redis_from_url", lambda url: client if url else None)
    return client


class TestRecordFeedback:
    def test_returns_false_below_threshold(self, fake_client):
        for _ in range(rt.FEEDBACK_THRESHOLD - 1):
            assert rt.record_feedback("redis://fake") is False

    def test_returns_true_exactly_on_the_call_that_crosses_the_threshold(self, fake_client):
        for _ in range(rt.FEEDBACK_THRESHOLD - 1):
            assert rt.record_feedback("redis://fake") is False
        assert rt.record_feedback("redis://fake") is True

    def test_resets_after_crossing_so_the_next_batch_starts_fresh(self, fake_client):
        for _ in range(rt.FEEDBACK_THRESHOLD):
            rt.record_feedback("redis://fake")

        for _ in range(rt.FEEDBACK_THRESHOLD - 1):
            assert rt.record_feedback("redis://fake") is False
        assert rt.record_feedback("redis://fake") is True

    def test_no_redis_url_is_a_no_op(self):
        """No client wired in at all (unlike fake_client's monkeypatch) —
        exercises the real safe_redis_from_url(None) short-circuit."""
        assert rt.record_feedback(None) is False


class TestRecordInteraction:
    def test_returns_false_below_threshold(self, fake_client):
        for _ in range(rt.INTERACTION_THRESHOLD - 1):
            assert rt.record_interaction("redis://fake") is False

    def test_returns_true_exactly_on_the_call_that_crosses_the_threshold(self, fake_client):
        for _ in range(rt.INTERACTION_THRESHOLD - 1):
            assert rt.record_interaction("redis://fake") is False
        assert rt.record_interaction("redis://fake") is True


class TestCountersAreIndependent:
    def test_interaction_calls_do_not_advance_the_feedback_counter(self, fake_client):
        for _ in range(rt.INTERACTION_THRESHOLD):
            rt.record_interaction("redis://fake")

        for _ in range(rt.FEEDBACK_THRESHOLD - 1):
            assert rt.record_feedback("redis://fake") is False
        assert rt.record_feedback("redis://fake") is True

    def test_feedback_crossing_does_not_reset_the_interaction_counter(self, fake_client):
        for _ in range(rt.INTERACTION_THRESHOLD - 5):
            rt.record_interaction("redis://fake")
        for _ in range(rt.FEEDBACK_THRESHOLD):
            rt.record_feedback("redis://fake")

        for _ in range(4):
            assert rt.record_interaction("redis://fake") is False
        assert rt.record_interaction("redis://fake") is True


class TestReset:
    def test_reset_drops_both_counters(self, fake_client):
        for _ in range(rt.FEEDBACK_THRESHOLD - 1):
            rt.record_feedback("redis://fake")
        for _ in range(rt.INTERACTION_THRESHOLD - 1):
            rt.record_interaction("redis://fake")

        rt.reset("redis://fake")

        for _ in range(rt.FEEDBACK_THRESHOLD - 1):
            assert rt.record_feedback("redis://fake") is False
        for _ in range(rt.INTERACTION_THRESHOLD - 1):
            assert rt.record_interaction("redis://fake") is False
