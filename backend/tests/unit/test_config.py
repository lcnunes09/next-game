"""Settings parsing helpers."""
from typing import Any

import pytest

from config import Settings


def _minimal_settings(**overrides: Any) -> Settings:
    base: dict[str, Any] = {
        "steam_api_key": "k",
        "steam_user_id": "76561198000000001",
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


def test_cors_origin_list_default_includes_local_and_docker_frontend(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Assert the built-in default, not whatever the environment happens to set —
    # otherwise a CORS_ALLOW_ORIGINS in the shell or CI silently defeats this test.
    monkeypatch.delenv("CORS_ALLOW_ORIGINS", raising=False)
    s = _minimal_settings()
    assert "http://localhost:3000" in s.cors_origin_list()
    assert "http://frontend:3000" in s.cors_origin_list()
