"""
PlayStation requests under the shared call rules (specs/platform-call-safety.md, Phase 4a).

One request is one entry in the shared day count and one in the 15-minute window.
The real RequestBuilder class is patched; `original` is a stand-in, so nothing is sent.
"""
import pytest

pytest.importorskip("lupa")
import fakeredis  # noqa: E402
import requests  # noqa: E402
from psnawp_api.core import psnawp_exceptions as px  # noqa: E402
from psnawp_api.core.request_builder import RequestBuilder  # noqa: E402

from services import call_guard as cg  # noqa: E402
from services import call_policy as cp  # noqa: E402
from services import psn, ps_plus_sync, psn_rate_limit as rl  # noqa: E402
from services import sync_messages  # noqa: E402

URL = "redis://fake"


@pytest.fixture(autouse=True)
def _wired(monkeypatch):
    client = fakeredis.FakeStrictRedis(server=fakeredis.FakeServer())
    wire = lambda url: client if url else None  # noqa: E731
    for module in (cp, cg, rl):
        monkeypatch.setattr(module, "safe_redis_from_url", wire)
    monkeypatch.setattr(rl, "_client", lambda url: client)
    for field in ("GAP_SECONDS", "SYNC_CAP", "DAY_CAP"):
        monkeypatch.delenv(f"NG_CALLS_PSN_{field}", raising=False)
    cp._warned.clear()
    original = RequestBuilder.request
    yield client
    RequestBuilder.request = original
    rl._RUN.set(None)


def install(answer):
    """Patch RequestBuilder.request with `answer()` as the real request, then hook it."""
    calls = []

    def fake(self, *a, **k):
        calls.append(1)
        return answer()

    RequestBuilder.request = fake
    rl.install_hook(URL)
    rl.new_run(URL)
    return calls


def send():
    return RequestBuilder.request(object.__new__(RequestBuilder), "GET", url="https://example.invalid")


def test_a_request_is_counted_once_in_each_window():
    install(lambda: "ok")
    send()
    assert cp.calls_today(URL, "psn") == 1
    assert rl.requests_in_window(URL) == 1


def test_the_day_cap_stops_the_next_request_before_it_is_sent(monkeypatch):
    monkeypatch.setenv("NG_CALLS_PSN_DAY_CAP", "2")
    calls = install(lambda: "ok")
    send(); send()
    with pytest.raises(cp.CallBlocked) as blocked:
        send()
    assert blocked.value.reason == cp.DAILY_CAP
    assert len(calls) == 2


def test_the_sync_cap_counts_from_the_start_of_each_run(monkeypatch):
    monkeypatch.setenv("NG_CALLS_PSN_SYNC_CAP", "2")
    install(lambda: "ok")
    send(); send()
    with pytest.raises(cp.CallBlocked) as blocked:
        send()
    assert blocked.value.reason == cp.SYNC_CAP
    rl.new_run(URL)
    send()  # a new run has its own allowance


def test_a_slow_down_is_counted_and_passed_on_unchanged():
    def slow():
        raise px.PSNAWPTooManyRequestsError("slow down")

    install(slow)
    with pytest.raises(px.PSNAWPTooManyRequestsError):
        send()
    assert cp.calls_today(URL, "psn") == 1


def test_three_slow_downs_in_a_row_rest_the_service():
    def slow():
        raise px.PSNAWPTooManyRequestsError("slow down")

    install(slow)
    for _ in range(cg.STREAK_LIMIT):
        with pytest.raises(px.PSNAWPTooManyRequestsError):
            send()
    assert cp.paused_until(URL, "psn") is not None
    with pytest.raises(cp.CallBlocked) as blocked:
        send()
    assert blocked.value.reason == cp.PAUSED


def test_a_success_ends_the_streak():
    answers = [px.PSNAWPTooManyRequestsError("x")] * 2 + ["ok"] + [px.PSNAWPTooManyRequestsError("x")] * 2

    def answer():
        a = answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a

    install(answer)
    for item in range(5):
        try:
            send()
        except px.PSNAWPTooManyRequestsError:
            pass
    assert cp.paused_until(URL, "psn") is None


def test_a_rejected_sign_in_is_not_a_slow_down():
    def rejected():
        raise px.PSNAWPUnauthorizedError("nope")

    install(rejected)
    for _ in range(cg.STREAK_LIMIT + 1):
        with pytest.raises(px.PSNAWPUnauthorizedError):
            send()
    assert cp.paused_until(URL, "psn") is None


def test_outages_feed_the_same_streak():
    def down():
        raise requests.ConnectionError("down")

    install(down)
    for _ in range(cg.STREAK_LIMIT):
        with pytest.raises(requests.ConnectionError):
            send()
    assert cp.paused_until(URL, "psn") is not None


# ── What the person sees ──────────────────────────────────────────────────────

@pytest.mark.parametrize("reason,kind,message", [
    (cp.DAILY_CAP, psn.PSNBudgetStopped, sync_messages.PSN_LIMIT_REACHED),
    (cp.SYNC_CAP, psn.PSNBudgetStopped, sync_messages.PSN_LIMIT_REACHED),
    (cp.REDIS_UNAVAILABLE, psn.PSNBudgetStopped, sync_messages.PSN_BUDGET_UNAVAILABLE),
    (cp.PAUSED, psn.PSNThrottled, sync_messages.PSN_THROTTLED),
    (cp.BREAKER_OPEN, psn.PSNUnavailable, sync_messages.PSN_UNAVAILABLE),
])
def test_a_stop_from_the_shared_rules_is_never_a_sign_in_failure(reason, kind, message):
    error = psn._classify_fetch_error(cp.CallBlocked("psn", reason))
    assert type(error) is kind
    assert str(error) == message
    assert message not in sync_messages.LEGACY_SIGN_IN_MESSAGES


# ── The catalogue page request shares the same count ──────────────────────────

def test_a_catalogue_page_is_counted_once_in_each_window(monkeypatch):
    class FakeHttp:
        def __init__(self, **kw): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def get(self, url, headers=None):
            return type("R", (), {"status_code": 200, "raise_for_status": lambda s: None, "json": lambda s: {}})()

    monkeypatch.setattr(ps_plus_sync.httpx, "Client", FakeHttp)
    monkeypatch.setattr(ps_plus_sync.settings, "redis_url", URL)
    rl.new_run(URL)
    ps_plus_sync._fetch_page("token", 0)
    assert cp.calls_today(URL, "psn") == 1
    assert rl.requests_in_window(URL) == 1


def test_a_breaker_stop_is_worded_as_an_outage_not_a_slow_down():
    error = psn._classify_fetch_error(cp.CallBlocked("psn", cp.BREAKER_OPEN))
    assert type(error) is psn.PSNUnavailable
    assert str(error) == sync_messages.PSN_UNAVAILABLE


# ── Linking stays outside the caps ────────────────────────────────────────────

def test_linking_is_not_refused_by_a_rest_but_is_still_counted():
    install(lambda: "ok")
    cp.pause(URL, "psn", 3600)
    with pytest.raises(cp.CallBlocked):
        send()
    with rl.linking():
        assert send() == "ok"
    assert rl.requests_in_window(URL) == 1
    assert cp.calls_today(URL, "psn") == 1
    with pytest.raises(cp.CallBlocked):  # back under the rules afterwards
        send()


def test_linking_a_slow_down_does_not_feed_the_rest_streak():
    def slow():
        raise px.PSNAWPTooManyRequestsError("x")

    install(slow)
    with rl.linking():
        for _ in range(cg.STREAK_LIMIT + 1):
            with pytest.raises(px.PSNAWPTooManyRequestsError):
                send()
    assert cp.paused_until(URL, "psn") is None


# ── The catalogue page request ────────────────────────────────────────────────

def _page_http(monkeypatch, status=200, raises=None):
    class Fake:
        def __init__(self, **kw): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def get(self, url, headers=None):
            if raises:
                raise raises
            return type("R", (), {"status_code": status, "raise_for_status": lambda s: None, "json": lambda s: {}})()

    monkeypatch.setattr(ps_plus_sync.httpx, "Client", Fake)
    monkeypatch.setattr(ps_plus_sync.settings, "redis_url", URL)
    rl.new_run(URL)


@pytest.mark.parametrize("status,kind", [(429, psn.PSNThrottled), (503, psn.PSNUnavailable), (500, psn.PSNUnavailable)])
def test_a_catalogue_slow_down_or_outage_is_a_stop_not_a_crash(monkeypatch, status, kind):
    _page_http(monkeypatch, status)
    with pytest.raises(kind):
        ps_plus_sync._fetch_page("token", 0)


def test_a_catalogue_401_is_a_rejected_sign_in(monkeypatch):
    _page_http(monkeypatch, 401)
    with pytest.raises(psn.PSNAuthenticationError):
        ps_plus_sync._fetch_page("token", 0)


def test_a_blocked_catalogue_request_is_a_stop_not_a_crash(monkeypatch):
    _page_http(monkeypatch)
    cp.pause(URL, "psn", 3600)
    with pytest.raises(psn.PSNThrottled):
        ps_plus_sync._fetch_page("token", 0)


def test_catalogue_timeouts_count_as_failures_and_rest_the_service(monkeypatch):
    import httpx

    _page_http(monkeypatch, raises=httpx.ReadTimeout("slow"))
    for _ in range(cg.STREAK_LIMIT):
        with pytest.raises(psn.PSNUnavailable):
            ps_plus_sync._fetch_page("token", 0)
    assert cp.paused_until(URL, "psn") is not None
