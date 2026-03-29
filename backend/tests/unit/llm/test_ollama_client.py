"""Unit tests for llm.ollama_client model resolution and logging hooks."""
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

import llm.ollama_client as oc


@pytest.fixture
def mock_settings() -> SimpleNamespace:
    return SimpleNamespace(ollama_model="openhermes", ollama_base_url="http://localhost:11434")


def test_resolve_model_returns_configured_when_tagged_name_on_server(mock_settings: SimpleNamespace) -> None:
    mock_client = MagicMock()
    mock_client.list.return_value = {"models": [{"model": "openhermes:latest"}]}
    with patch.object(oc, "settings", mock_settings):
        with patch.object(oc, "_get_client", return_value=mock_client):
            assert oc._resolve_model() == "openhermes"


def test_resolve_model_returns_fallback_when_primary_missing(mock_settings: SimpleNamespace) -> None:
    mock_client = MagicMock()
    mock_client.list.return_value = {"models": [{"model": "mistral:7b"}]}
    with patch.object(oc, "settings", mock_settings):
        with patch.object(oc, "_get_client", return_value=mock_client):
            assert oc._resolve_model() == oc.FALLBACK_MODEL


def test_resolve_model_returns_configured_when_no_models_on_server(mock_settings: SimpleNamespace) -> None:
    mock_client = MagicMock()
    mock_client.list.return_value = {"models": []}
    with patch.object(oc, "settings", mock_settings):
        with patch.object(oc, "_get_client", return_value=mock_client):
            assert oc._resolve_model() == "openhermes"


def test_resolve_model_returns_configured_when_list_raises(mock_settings: SimpleNamespace) -> None:
    mock_client = MagicMock()
    mock_client.list.side_effect = OSError("connection refused")
    with patch.object(oc, "settings", mock_settings):
        with patch.object(oc, "_get_client", return_value=mock_client):
            assert oc._resolve_model() == "openhermes"
