"""
The platform-call usage lines shown by `next-game status` (specs/platform-call-safety.md, Phase 7).

Every service is listed with today's calls against its daily cap and a state. Only fixed words and
counts: no accounts, tokens, gamertags or game names.
"""
import re
from datetime import datetime, timezone

import pytest

from services import call_policy, call_usage_cli

NOW = datetime(2026, 12, 27, 12, 0, tzinfo=timezone.utc).timestamp()


@pytest.fixture(autouse=True)
def _fake_redis(monkeypatch):
    pytest.importorskip("lupa")
    import fakeredis

    client = fakeredis.FakeStrictRedis(server=fakeredis.FakeServer())
    monkeypatch.setattr(call_policy, "safe_redis_from_url", lambda url: client if url else None)
    monkeypatch.setattr(call_usage_cli.settings, "redis_url", "redis://fake", raising=False)
    call_policy._warned.clear()
    return client


def _by_service(lines):
    return {line.split()[0]: line for line in lines if line.split() and line.split()[0] in call_policy.SERVICES}


def test_every_service_is_listed_with_its_count_and_cap():
    for _ in range(3):
        call_policy.record_call("redis://fake", "xbox", now=NOW)
    code, lines = call_usage_cli.run(["status"], now=NOW)
    assert code == 0
    rows = _by_service(lines)
    assert set(rows) == set(call_policy.SERVICES)
    assert re.search(r"\b3 / 600\b", rows["xbox"]) and rows["xbox"].rstrip().endswith("ok")
    assert re.search(r"\b0 / 200\b", rows["psn"])


def test_a_service_near_its_cap_is_slowed():
    for _ in range(int(0.8 * call_policy.limits_for("nintendo").day_cap)):
        call_policy.record_call("redis://fake", "nintendo", now=NOW)
    _, lines = call_usage_cli.run(["status"], now=NOW)
    assert _by_service(lines)["nintendo"].rstrip().endswith("slowed")


def test_a_resting_service_says_until_when():
    call_policy.pause("redis://fake", "igdb", 3600, now=NOW)
    _, lines = call_usage_cli.run(["status"], now=NOW)
    assert "paused until 13:00 UTC" in _by_service(lines)["igdb"]


def test_the_header_names_the_day_and_the_counts_are_not_a_promise():
    _, lines = call_usage_cli.run(["status"], now=NOW)
    assert lines[0].startswith("Platform calls today (UTC day, 2026-12-27)")


def test_an_unreadable_count_is_said_plainly(monkeypatch):
    monkeypatch.setattr(call_policy, "safe_redis_from_url", lambda url: None)
    code, lines = call_usage_cli.run(["status"], now=NOW)
    assert code == 0
    row = _by_service(lines)["xbox"]
    assert "count unavailable" in row and row.rstrip().endswith("unknown")


def test_it_prints_nothing_personal():
    _, lines = call_usage_cli.run(["status"], now=NOW)
    text = "\n".join(lines).lower()
    for word in ("token", "gamertag", "@", "bearer", "http"):
        assert word not in text


def test_an_unknown_word_shows_the_usage():
    code, lines = call_usage_cli.run(["now"], now=NOW)
    assert code == 2 and lines == [call_usage_cli.USAGE]


def test_an_open_circuit_breaker_shows_as_paused(_fake_redis):
    _fake_redis.set("calls:hltb:breaker", repr(NOW + 900), ex=900)
    _, lines = call_usage_cli.run(["status"], now=NOW)
    assert "paused until 12:15 UTC" in _by_service(lines)["hltb"]


def test_a_breaker_that_has_run_out_is_not_shown(_fake_redis):
    _fake_redis.set("calls:hltb:breaker", repr(NOW - 5))
    _, lines = call_usage_cli.run(["status"], now=NOW)
    assert _by_service(lines)["hltb"].rstrip().endswith("ok")


def test_the_longer_of_a_rest_and_a_breaker_is_shown(_fake_redis):
    call_policy.pause("redis://fake", "igdb", 3600, now=NOW)
    _fake_redis.set("calls:igdb:breaker", repr(NOW + 900), ex=900)
    _, lines = call_usage_cli.run(["status"], now=NOW)
    assert "paused until 13:00 UTC" in _by_service(lines)["igdb"]


def test_every_service_has_its_own_name_for_people():
    labels = [call_policy.label(service) for service in call_policy.SERVICES]
    assert all(labels) and len(set(labels)) == len(labels)
