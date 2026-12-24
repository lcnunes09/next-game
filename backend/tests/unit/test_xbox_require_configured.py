"""require_configured() turns the settings problem into the error users see."""
import pytest

from services import xbox


def test_require_configured_raises_with_the_specific_problem(monkeypatch):
    monkeypatch.setattr(xbox.settings, "xbox_client_id", "not-a-guid")
    monkeypatch.setattr(xbox.settings, "xbox_client_secret", "s~ecret")
    with pytest.raises(xbox.XboxNotConfigured) as err:
        xbox.require_configured()
    assert "Application (client) ID" in str(err.value)
    assert "not-a-guid" not in str(err.value)


def test_require_configured_passes_for_a_well_formed_setup(monkeypatch):
    monkeypatch.setattr(xbox.settings, "xbox_client_id", "12345678-1234-1234-1234-123456789abc")
    monkeypatch.setattr(xbox.settings, "xbox_client_secret", "s~ecret")
    xbox.require_configured()
