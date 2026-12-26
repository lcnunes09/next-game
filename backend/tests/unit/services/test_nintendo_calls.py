"""
Nintendo requests under the shared call rules (specs/platform-call-safety.md, Phase 4b).

Requests are mocked with respx; the Redis is a fake. The 9 second gap is checked
on its own against the real bucket and is skipped elsewhere, so nothing waits.
"""
import httpx
import pytest
import respx

pytest.importorskip("lupa")

from services import call_guard as cg  # noqa: E402
from services import call_policy as cp  # noqa: E402
from services import nintendo, sync_messages  # noqa: E402
from tasks.sync_tasks import run_switch_sync  # noqa: E402

pytestmark = pytest.mark.usefixtures("open_nintendo_calls")

URL = "redis://fake"
TOKEN_URL = f"{nintendo.NA_API_BASE}/api/token"
DEVICES = f"{nintendo.MOON_API_BASE}{nintendo.OWNED_DEVICES_PATH}"


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.setattr(cp, "wait_for_gap", lambda *a, **k: None)
    for field in ("GAP_SECONDS", "SYNC_CAP", "DAY_CAP"):
        monkeypatch.delenv(f"NG_CALLS_NINTENDO_{field}", raising=False)
    cp._warned.clear()
    nintendo._RUN.set(None)


def mint_ok():
    return respx.post(TOKEN_URL).mock(return_value=httpx.Response(200, json={"access_token": "a", "id_token": "i"}))


def test_the_gap_between_calls_is_nine_seconds_and_one_call_deep():
    bucket = cp._gap_bucket("nintendo")
    from services import rate_limiter as rl

    assert rl.BUCKETS[bucket].capacity == 1
    assert round(1 / rl.BUCKETS[bucket].rate, 3) == 9.0


@respx.mock
def test_each_request_is_counted_once():
    mint_ok()
    respx.get(DEVICES).mock(return_value=httpx.Response(200, json={"ownedDevices": []}))
    nintendo.fetch_library("session", "na")
    assert cp.calls_today(URL, "nintendo") == 2


@respx.mock
def test_the_sync_cap_stops_a_run_with_a_plain_message(monkeypatch):
    monkeypatch.setenv("NG_CALLS_NINTENDO_SYNC_CAP", "1")
    mint_ok()
    devices = respx.get(DEVICES).mock(return_value=httpx.Response(200, json={"ownedDevices": []}))
    with pytest.raises(nintendo.NintendoRequestRejectedError) as stop:
        nintendo.fetch_library("session", "na")
    assert str(stop.value) == sync_messages.SWITCH_LIMIT_REACHED
    assert devices.call_count == 0


@respx.mock
def test_a_429_is_a_slow_down_not_a_sign_in_failure():
    respx.post(TOKEN_URL).mock(return_value=httpx.Response(429))
    with pytest.raises(nintendo.NintendoRequestRejectedError) as stop:
        nintendo.fetch_library("session", "na")
    assert str(stop.value) == sync_messages.SWITCH_THROTTLED
    assert str(stop.value) not in sync_messages.TOKEN_EXPIRED_MESSAGES


@respx.mock
def test_an_outage_on_the_token_request_is_not_a_sign_in_failure():
    respx.post(TOKEN_URL).mock(return_value=httpx.Response(503))
    with pytest.raises(nintendo.NintendoRequestRejectedError):
        nintendo.fetch_library("session", "na")


@respx.mock
def test_a_dropped_connection_on_the_token_request_is_not_a_sign_in_failure():
    respx.post(TOKEN_URL).mock(side_effect=httpx.ConnectError("down"))
    with pytest.raises(nintendo.NintendoRequestRejectedError):
        nintendo.fetch_library("session", "na")


@respx.mock
def test_a_rejected_token_request_is_a_sign_in_failure():
    respx.post(TOKEN_URL).mock(return_value=httpx.Response(401))
    with pytest.raises(nintendo.NintendoAuthenticationError):
        nintendo.fetch_library("session", "na")


@respx.mock
def test_three_slow_downs_in_a_row_rest_the_service_and_stop_further_calls():
    route = respx.post(TOKEN_URL).mock(return_value=httpx.Response(429))
    for _ in range(cg.STREAK_LIMIT):
        with pytest.raises(nintendo.NintendoRequestRejectedError):
            nintendo.fetch_library("session", "na")
    assert cp.paused_until(URL, "nintendo") is not None
    sent = route.call_count
    with pytest.raises(nintendo.NintendoRequestRejectedError):
        nintendo.fetch_library("session", "na")
    assert route.call_count == sent  # held back before sending


def test_with_no_redis_nothing_is_sent(monkeypatch):
    monkeypatch.setattr(cp, "safe_redis_from_url", lambda url: None)
    with respx.mock(assert_all_called=False) as router:
        route = router.post(TOKEN_URL).mock(return_value=httpx.Response(200, json={"access_token": "a"}))
        with pytest.raises(nintendo.NintendoRequestRejectedError) as stop:
            nintendo.fetch_library("session", "na")
    assert str(stop.value) == sync_messages.SWITCH_BUDGET_UNAVAILABLE
    assert route.call_count == 0


@respx.mock
def test_linking_still_works_during_a_rest_and_is_counted():
    cp.pause(URL, "nintendo", 3600)
    respx.post(f"{nintendo.NA_API_BASE}/api/session_token").mock(
        return_value=httpx.Response(200, json={"session_token": "s.s.s"})
    )
    respx.post(TOKEN_URL).mock(return_value=httpx.Response(200, json={"access_token": "a"}))
    respx.get(f"{nintendo.NA_ACCOUNT_API_BASE}/users/me").mock(
        return_value=httpx.Response(200, json={"id": "n", "nickname": "P"})
    )
    assert nintendo.link_account("code", "verifier")["na_id"] == "n"
    assert cp.calls_today(URL, "nintendo") == 3


@respx.mock
def test_a_stopped_sync_is_recorded_as_a_stop_by_the_task(db):
    import platforms
    from models import PlatformAccount
    from tests.conftest import make_user

    user = make_user(db)
    account = PlatformAccount(user_id=user.id, platform=platforms.SWITCH, platform_user_id="n", oauth_token="tok")
    db.add(account)
    db.commit()
    respx.post(TOKEN_URL).mock(return_value=httpx.Response(429))

    assert run_switch_sync(db, account) == {"error": "request_rejected"}
    assert account.sync_last_error == sync_messages.SWITCH_THROTTLED
    assert account.sync_last_error not in sync_messages.TOKEN_EXPIRED_MESSAGES


@respx.mock
def test_a_gap_wait_that_runs_out_is_a_slow_down_message_not_a_raw_one(monkeypatch):
    from services.rate_limiter import RateLimitTimeout

    def too_slow(*a, **k):
        raise RateLimitTimeout("calls_nintendo")

    monkeypatch.setattr(cp, "wait_for_gap", too_slow)
    mint_ok()
    with pytest.raises(nintendo.NintendoRequestRejectedError) as stop:
        nintendo.fetch_library("session", "na")
    assert str(stop.value) == sync_messages.SWITCH_THROTTLED


@respx.mock
def test_a_sync_with_no_console_still_ends_the_rest_steps(db, monkeypatch):
    import platforms
    from models import PlatformAccount
    from tests.conftest import make_user

    ended = []
    monkeypatch.setattr("services.call_guard.finish_sync", lambda url, service, ok: ended.append((service, ok)))
    user = make_user(db)
    account = PlatformAccount(user_id=user.id, platform=platforms.SWITCH, platform_user_id="n", oauth_token="tok")
    db.add(account)
    db.commit()
    mint_ok()
    respx.get(DEVICES).mock(return_value=httpx.Response(200, json={"ownedDevices": []}))

    assert run_switch_sync(db, account) == {"error": "no_paired_device"}
    assert ended == [("nintendo", True)]
