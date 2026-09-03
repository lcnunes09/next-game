"""Tests for services.redis_client.safe_redis_from_url."""

from unittest.mock import MagicMock, patch

import pytest

from services import redis_client
from services.redis_client import safe_redis_from_url


@pytest.fixture(autouse=True)
def _clear_client_cache():
    redis_client._CLIENT_CACHE.clear()
    yield
    redis_client._CLIENT_CACHE.clear()


def test_safe_redis_returns_none_for_test_sentinel_url():
    assert safe_redis_from_url("redis://invalid-redis:1/0") is None


def test_safe_redis_returns_none_for_empty_url():
    assert safe_redis_from_url("") is None
    assert safe_redis_from_url(None) is None


def test_safe_redis_returns_client_when_from_url_succeeds():
    fake = MagicMock()
    with patch("redis.from_url", return_value=fake) as mock_from_url:
        out = safe_redis_from_url("redis://127.0.0.1:6379/0", decode_responses=True)
    assert out is fake
    mock_from_url.assert_called_once()
    call_kw = mock_from_url.call_args.kwargs
    assert call_kw["decode_responses"] is True
    assert call_kw["socket_connect_timeout"] == 1
    assert call_kw["socket_timeout"] == 2


def test_safe_redis_returns_none_when_from_url_raises():
    with patch("redis.from_url", side_effect=OSError("no redis")):
        assert safe_redis_from_url("redis://127.0.0.1:6379/0") is None


def test_safe_redis_reuses_the_same_client_for_the_same_url_and_kwargs():
    with patch("redis.from_url", side_effect=lambda *a, **k: MagicMock()) as mock_from_url:
        first = safe_redis_from_url("redis://127.0.0.1:6379/0", decode_responses=True)
        second = safe_redis_from_url("redis://127.0.0.1:6379/0", decode_responses=True)
    assert first is second
    mock_from_url.assert_called_once()


def test_safe_redis_builds_a_separate_client_per_distinct_kwarg_signature():
    with patch("redis.from_url", side_effect=lambda *a, **k: MagicMock()) as mock_from_url:
        bare = safe_redis_from_url("redis://127.0.0.1:6379/0")
        decoded = safe_redis_from_url("redis://127.0.0.1:6379/0", decode_responses=True)
    assert bare is not decoded
    assert mock_from_url.call_count == 2


def test_safe_redis_builds_a_separate_client_per_distinct_url():
    with patch("redis.from_url", side_effect=lambda *a, **k: MagicMock()) as mock_from_url:
        first = safe_redis_from_url("redis://127.0.0.1:6379/0")
        second = safe_redis_from_url("redis://127.0.0.1:6379/1")
    assert first is not second
    assert mock_from_url.call_count == 2


def test_safe_redis_does_not_cache_a_failed_connection_attempt():
    fake = MagicMock()
    with patch("redis.from_url", side_effect=[OSError("no redis"), fake]) as mock_from_url:
        first = safe_redis_from_url("redis://127.0.0.1:6379/0")
        second = safe_redis_from_url("redis://127.0.0.1:6379/0")
    assert first is None
    assert second is fake
    assert mock_from_url.call_count == 2
