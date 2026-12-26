"""
Xbox library reads under the shared call rules (specs/platform-call-safety.md, Phase 3).

A fake client stands in for xbox-webapi: every request it makes goes through its
`session.request`, which is the one place the guard is attached, so these tests
see exactly what a real sync would send. Time and sleeping are injected, so
nothing waits.
"""
import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

pytest.importorskip("lupa")
import fakeredis  # noqa: E402

from services import call_guard as cg  # noqa: E402
from services import call_policy as cp  # noqa: E402
from services import fetch_log, xbox  # noqa: E402

URL = "redis://fake"
NOON = 1_798_286_400.0  # 2026-12-26 12:00:00 UTC


def reply(status=200, retry_after=None, payload=None):
    headers = {} if retry_after is None else {"Retry-After": str(retry_after)}
    return SimpleNamespace(status_code=status, headers=headers, json=lambda: payload or {})


class FakeSession:
    """Answers each request from `answer(url)`; records every request."""

    def __init__(self, answer):
        self.answer = answer
        self.requests = []

    async def request(self, method, url, **kwargs):
        self.requests.append(url)
        return self.answer(url)

    async def get(self, url, **kwargs):
        return await self.request("GET", url, **kwargs)


class FakeClient:
    """Just enough of XboxLiveClient: each provider call is one session request."""

    xuid = "1000"

    def __init__(self, session, titles):
        self.session = session
        self._titles = titles
        self.profile = SimpleNamespace(get_profile_by_xuid=self._profile)
        self.titlehub = SimpleNamespace(get_title_history=self._history)
        self.userstats = SimpleNamespace(get_stats=self._stats)
        self.achievements = SimpleNamespace(HEADERS_GAME_PROGRESS={})

    async def _profile(self, xuid):
        await self.session.request("GET", "profile")
        return SimpleNamespace(profile_users=[])

    async def _history(self, xuid, **kwargs):
        response = await self.session.request("GET", "titlehub")
        if response.status_code >= 400:
            raise RuntimeError("HTTP error")
        return SimpleNamespace(titles=[
            SimpleNamespace(title_id=t, name=f"Game {t}", devices=["XboxSeries"],
                            service_config_id=f"scid-{t}", title_history=None, detail=None, display_image=None)
            for t in self._titles
        ])

    async def _stats(self, xuid, scid):
        response = await self.session.request("GET", f"stats/{scid}")
        if response.status_code == 404:
            raise RuntimeError("404 Not Found")  # what raise_for_status gives a title without the stat
        return SimpleNamespace(statlistscollection=[SimpleNamespace(stats=[SimpleNamespace(value="120")])])


@pytest.fixture(autouse=True)
def _wired(monkeypatch):
    client = fakeredis.FakeStrictRedis(server=fakeredis.FakeServer())
    wire = lambda url: client if url else None  # noqa: E731
    from services import rate_limiter as rl
    for module in (cp, cg, rl):
        monkeypatch.setattr(module, "safe_redis_from_url", wire)
    monkeypatch.setattr(cp, "wait_for_gap", lambda *a, **k: None)
    monkeypatch.setattr(xbox, "_REDIS_URL", URL, raising=False)
    monkeypatch.delenv("NG_CALLS_MAX_ATTEMPTS", raising=False)
    for field in ("GAP_SECONDS", "SYNC_CAP", "DAY_CAP"):
        monkeypatch.delenv(f"NG_CALLS_XBOX_{field}", raising=False)
    cp._warned.clear()
    return client


class Clock:
    def __init__(self):
        self.t = NOON
        self.slept = []

    def now(self):
        return self.t

    async def sleep(self, seconds):
        self.slept.append(seconds)
        self.t += seconds


def build(answer, titles, clock=None):
    """A guarded fake client plus the budget that guards it."""
    clock = clock or Clock()
    session = FakeSession(answer)
    client = FakeClient(session, titles)
    budget = cp.CallBudget(URL, "xbox")
    xbox.guard_session(client, budget, URL, clock=clock.now, sleep=clock.sleep)
    return client, session, budget, clock


def ok_answer(url):
    return reply(200, payload={"achievements": [], "pagingInfo": {"totalRecords": 0}})


def run(coro):
    return asyncio.run(coro)


# ── Every request is guarded ──────────────────────────────────────────────────

def test_every_request_is_counted_and_spaced():
    client, session, budget, _ = build(ok_answer, ["1", "2"])
    snapshot = run(xbox.collect_library(client, {}))

    assert snapshot["stopped"] is None
    # profile + title list + (stats + achievements) per title
    assert len(session.requests) == 2 + 2 * 2
    assert budget.sync_calls == len(session.requests)
    assert cp.calls_today(URL, "xbox", now=NOON) == len(session.requests)


def test_a_missing_stat_is_counted_but_is_not_an_error():
    def answer(url):
        return reply(404) if url.startswith("stats/") else ok_answer(url)

    client, session, budget, _ = build(answer, ["1"])
    snapshot = run(xbox.collect_library(client, {}))

    assert snapshot["stopped"] is None
    assert snapshot["titles"][0].playtime_minutes is None
    assert snapshot["fetched_ids"] == ["1"]
    assert budget.sync_calls == len(session.requests)
    # A 404 is an answer, so it neither rests the service nor feeds the breaker.
    assert cp.paused_until(URL, "xbox", now=NOON) is None


# ── Slow-downs ────────────────────────────────────────────────────────────────

def test_a_429_waits_for_the_stated_time_and_then_carries_on():
    seen = {"stats/scid-1": 0}

    def answer(url):
        if url == "stats/scid-1" and seen[url] == 0:
            seen[url] += 1
            return reply(429, retry_after=7)
        return ok_answer(url)

    client, session, _, clock = build(answer, ["1"])
    snapshot = run(xbox.collect_library(client, {}))

    assert snapshot["stopped"] is None
    assert 7 in clock.slept
    assert snapshot["titles"][0].playtime_minutes == 120


def test_repeated_slow_downs_end_the_run_partial_and_rest_the_service():
    def answer(url):
        return reply(429, retry_after=2) if url.startswith("stats/") else ok_answer(url)

    client, session, _, _ = build(answer, ["1", "2", "3"])
    snapshot = run(xbox.collect_library(client, {}))

    assert snapshot["stopped"] in (cp.PAUSED, cp.THROTTLED)
    assert [t.title_id for t in snapshot["titles"]] == ["1", "2", "3"]  # nothing dropped
    assert snapshot["fetched_ids"] == []
    assert cp.paused_until(URL, "xbox", now=NOON) is not None


def test_a_rejected_sign_in_is_not_swallowed():
    def answer(url):
        return reply(401) if url == "titlehub" else ok_answer(url)

    client, *_ = build(answer, ["1"])
    with pytest.raises(cg.CallRejected):
        run(xbox.collect_library(client, {}))


def test_a_rejected_sign_in_means_auth_expired():
    async def boom():
        raise cg.CallRejected("xbox", 401)

    with pytest.raises(xbox.XboxAuthExpired):
        run(xbox.auth_errors_as_expired(boom()))


# ── Caps and resuming ─────────────────────────────────────────────────────────

def test_the_sync_cap_ends_the_run_partial_and_keeps_every_title(monkeypatch):
    monkeypatch.setenv("NG_CALLS_XBOX_SYNC_CAP", "6")  # profile + list + two titles
    client, session, _, _ = build(ok_answer, ["1", "2", "3", "4"])
    snapshot = run(xbox.collect_library(client, {}))

    assert snapshot["stopped"] == cp.SYNC_CAP
    assert len(session.requests) == 6
    assert [t.title_id for t in snapshot["titles"]] == ["1", "2", "3", "4"]
    assert snapshot["fetched_ids"] == ["1", "2"]


def test_the_daily_cap_stops_the_run_even_when_the_sync_cap_has_room(monkeypatch):
    monkeypatch.setenv("NG_CALLS_XBOX_DAY_CAP", "4")
    client, session, _, _ = build(ok_answer, ["1", "2", "3"])
    snapshot = run(xbox.collect_library(client, {}))

    assert snapshot["stopped"] == cp.DAILY_CAP
    assert len(session.requests) == 4


def test_a_cap_in_the_first_calls_leaves_nothing_fetched():
    client, *_ = build(ok_answer, ["1"])
    cp.pause(URL, "xbox", 3600, now=NOON)
    with pytest.raises(cp.CallBlocked):
        run(xbox.collect_library(client, {}))


def test_later_runs_continue_where_the_last_stopped_until_every_title_is_covered(monkeypatch):
    monkeypatch.setenv("NG_CALLS_XBOX_SYNC_CAP", "6")
    titles = ["1", "2", "3", "4", "5"]
    log: dict[str, datetime] = {}
    covered: list[str] = []
    for day in range(5):
        client, *_ = build(ok_answer, titles)
        snapshot = run(xbox.collect_library(client, log))
        stamp = datetime(2026, 12, 26, tzinfo=timezone.utc) + timedelta(days=day)
        for title_id in snapshot["fetched_ids"]:
            log[title_id] = stamp
            covered.append(title_id)
        if set(covered) == set(titles):
            break
    assert set(covered) == set(titles)
    assert covered[:2] == ["1", "2"]  # first run: first two titles
    assert covered[2:4] == ["3", "4"]  # second run picks up after them
    assert len(set(covered[:5])) == 5  # no title is read twice before all were read once


# ── Resume order ──────────────────────────────────────────────────────────────

def test_never_fetched_titles_come_first_then_oldest_first():
    old = datetime(2026, 12, 1, tzinfo=timezone.utc)
    newer = datetime(2026, 12, 20, tzinfo=timezone.utc)
    ordered = fetch_log.resume_order(["a", "b", "c", "d"], {"a": newer, "c": old}, key=lambda x: x)
    assert ordered == ["b", "d", "c", "a"]


def test_resume_order_is_stable_for_ties():
    ordered = fetch_log.resume_order(["x", "y", "z"], {}, key=lambda x: x)
    assert ordered == ["x", "y", "z"]


# ── The real xbox-webapi Session ──────────────────────────────────────────────

def test_the_real_session_methods_go_through_the_guard():
    """`session.get` must reach the guard by calling `self.request`, not a copy of it."""
    from xbox.webapi.api.client import Session

    sent = []

    async def lower(method, url, **kwargs):
        sent.append(url)
        return reply(429, retry_after=3) if len(sent) == 1 else reply(200)

    auth = SimpleNamespace(
        refresh_tokens=lambda: asyncio.sleep(0),
        xsts_token=SimpleNamespace(authorization_header_value="XBL3.0 x=y"),
        session=SimpleNamespace(request=lower),
    )
    client = SimpleNamespace(session=Session(auth))
    clock = Clock()
    xbox.guard_session(client, cp.CallBudget(URL, "xbox"), URL, clock=clock.now, sleep=clock.sleep)

    response = run(client.session.get("https://example.test/a"))

    assert response.status_code == 200
    assert sent == ["https://example.test/a", "https://example.test/a"]
    assert 3 in clock.slept


def test_linking_reads_the_profile_outside_the_caps(monkeypatch):
    seen = {}

    async def fake_with_client(token, work, *, guarded=True):
        seen["guarded"] = guarded
        return "ok"

    monkeypatch.setattr(xbox, "_with_client", fake_with_client)
    assert run(xbox.fetch_profile("tok")) == "ok"
    assert seen["guarded"] is False
