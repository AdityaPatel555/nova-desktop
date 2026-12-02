"""Unit tests for Ollama connectivity and model tag checks."""

import json
import urllib.error

from nova.models.ollama import check_ollama_availability


def test_ollama_available_with_target_model() -> None:
    def fake_fetch(_url: str, _timeout: float) -> bytes:
        return json.dumps({"models": [{"name": "qwen3.5:9b"}, {"name": "gemma3:4b"}]}).encode("utf-8")

    status = check_ollama_availability(fetcher=fake_fetch)
    assert status.reachable is True
    assert status.target_model == "qwen3.5:9b"
    assert status.target_model_installed is True
    assert status.installed_models == ["qwen3.5:9b", "gemma3:4b"]
    assert status.error is None


def test_ollama_available_without_target_model() -> None:
    def fake_fetch(_url: str, _timeout: float) -> bytes:
        return json.dumps({"models": [{"name": "gemma3:4b"}]}).encode("utf-8")

    status = check_ollama_availability(fetcher=fake_fetch)
    assert status.reachable is True
    assert status.target_model_installed is False
    assert status.installed_models == ["gemma3:4b"]


def test_ollama_unreachable_handled_gracefully() -> None:
    def fake_fetch(_url: str, _timeout: float) -> bytes:
        raise urllib.error.URLError("Connection refused")

    status = check_ollama_availability(fetcher=fake_fetch)
    assert status.reachable is False
    assert status.target_model_installed is False
    assert status.error is not None
    assert "unreachable" in status.error.lower()


def test_ollama_malformed_response_handled_gracefully() -> None:
    def fake_fetch(_url: str, _timeout: float) -> bytes:
        return b"not-json"

    status = check_ollama_availability(fetcher=fake_fetch)
    assert status.reachable is False
    assert status.error is not None
