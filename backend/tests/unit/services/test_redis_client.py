"""Tests for services.redis_client.safe_redis_from_url."""

from unittest.mock import MagicMock, patch

from services.redis_client import safe_redis_from_url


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
