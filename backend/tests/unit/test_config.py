"""Settings parsing helpers."""
from typing import Any

import pytest

from config import Settings


def _minimal_settings(**overrides: Any) -> Settings:
    base: dict[str, Any] = {
        "steam_api_key": "k",
        "igdb_client_id": "id",
        "igdb_client_secret": "secret",
        "auth_secret": "a" * 32,
        "api_secret_key": "b" * 32,
    }
    base.update(overrides)
    return Settings(**base)


def test_cors_origin_list_trims_and_splits() -> None:
    s = _minimal_settings(
        cors_allow_origins=" https://app.example.com ,https://staging.example.com ",
    )
    assert s.cors_origin_list() == ["https://app.example.com", "https://staging.example.com"]


def test_celery_redis_url_defaults_to_a_separate_db_from_redis_url(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Assert the built-in defaults, not whatever the environment happens to
    # set — same reasoning as the CORS default test below.
    monkeypatch.delenv("REDIS_URL", raising=False)
    monkeypatch.delenv("CELERY_REDIS_URL", raising=False)
    s = _minimal_settings()
    assert s.celery_redis_url != s.redis_url
    assert s.celery_redis_url == "redis://localhost:6379/1"
    assert s.redis_url == "redis://localhost:6379/0"


def test_celery_redis_url_is_independently_overridable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("REDIS_URL", raising=False)
    s = _minimal_settings(celery_redis_url="redis://otherhost:6379/1")
    assert s.celery_redis_url == "redis://otherhost:6379/1"
    # Overriding celery_redis_url alone must not drag redis_url along with it.
    assert s.redis_url != s.celery_redis_url


def test_cors_origin_list_default_includes_local_and_docker_frontend(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Assert the built-in default, not whatever the environment happens to set —
    # otherwise a CORS_ALLOW_ORIGINS in the shell or CI silently defeats this test.
    monkeypatch.delenv("CORS_ALLOW_ORIGINS", raising=False)
    s = _minimal_settings()
    assert "http://localhost:3000" in s.cors_origin_list()
    assert "http://frontend:3000" in s.cors_origin_list()
