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


class TestAllowedAppOrigins:
    def _settings(self, **kw):
        return Settings(_env_file=None, **kw)

    def test_default_is_localhost_with_its_loopback_aliases(self):
        origins = self._settings().allowed_app_origins()
        assert {"http://localhost:3000", "http://127.0.0.1:3000", "http://[::1]:3000"} <= origins

    def test_the_public_address_is_allowed_normalised(self):
        origins = self._settings(ng_public_url="HTTP://192.168.1.50:3000/").allowed_app_origins()
        assert "http://192.168.1.50:3000" in origins

    def test_look_alikes_are_not_allowed(self):
        origins = self._settings(ng_public_url="http://192.168.1.50:3000").allowed_app_origins()
        assert "http://localhost.evil.com" not in origins
        assert "http://localhost:30001" not in origins

# ── Xbox app registration checks ─────────────────────────────────────────────

_GUID = "12345678-1234-1234-1234-123456789abc"


def test_xbox_configured_with_a_guid_client_id_and_a_secret() -> None:
    s = _minimal_settings(xbox_client_id=_GUID, xbox_client_secret="s~ecret")
    assert s.xbox_configured is True
    assert s.xbox_config_problem is None


def test_xbox_not_configured_when_both_missing() -> None:
    s = _minimal_settings()
    assert s.xbox_configured is False
    assert "XBOX_CLIENT_ID" in s.xbox_config_problem


def test_xbox_unresolved_1password_reference_is_reported_as_such() -> None:
    # `.env.tpl` holds op:// references; if the secrets tool did not fill them
    # in, the app would send the literal text to Microsoft, which answers
    # "unauthorized_client". Catch it here with a clear message instead.
    s = _minimal_settings(
        xbox_client_id="op://NextGame/env/XBOX_CLIENT_ID", xbox_client_secret="s~ecret"
    )
    assert s.xbox_configured is False
    assert "1Password" in s.xbox_config_problem
    assert "XBOX_CLIENT_ID" in s.xbox_config_problem
    # A plain restart never re-reads 1Password, so the advice must name `up`.
    assert "next-game up" in s.xbox_config_problem
    assert "then run `next-game up`" in s.xbox_config_problem


@pytest.mark.parametrize("bad", ["your_application_client_id", "not-a-guid", "a" * 40])
def test_xbox_client_id_must_be_an_application_id_guid(bad: str) -> None:
    s = _minimal_settings(xbox_client_id=bad, xbox_client_secret="s~ecret")
    assert s.xbox_configured is False
    assert "Application (client) ID" in s.xbox_config_problem
    assert "1Password" in s.xbox_config_problem
    assert "docs/platforms.md" in s.xbox_config_problem


def test_xbox_secret_placeholder_is_rejected() -> None:
    s = _minimal_settings(xbox_client_id=_GUID, xbox_client_secret="your_client_secret_value")
    assert s.xbox_configured is False
    assert "XBOX_CLIENT_SECRET" in s.xbox_config_problem


def test_xbox_config_problem_never_contains_the_values() -> None:
    s = _minimal_settings(xbox_client_id="op://vault/item/SECRETISH", xbox_client_secret="hunter2")
    assert "SECRETISH" not in s.xbox_config_problem
    assert "hunter2" not in s.xbox_config_problem


def test_xbox_values_are_trimmed_so_the_checked_value_is_the_sent_value() -> None:
    # A Windows-edited .env leaves a carriage return on the line.
    s = _minimal_settings(xbox_client_id=f" {_GUID}\r", xbox_client_secret="s~ecret\r\n")
    assert s.xbox_client_id == _GUID
    assert s.xbox_client_secret == "s~ecret"
    assert s.xbox_configured is True


def test_xbox_guid_message_mentions_that_1password_wins_over_env() -> None:
    s = _minimal_settings(xbox_client_id="not-a-guid", xbox_client_secret="s~ecret")
    assert "instead of the one in .env" in s.xbox_config_problem
