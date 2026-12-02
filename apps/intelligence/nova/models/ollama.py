"""Local Ollama connectivity and model availability checks."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Callable

from nova.ipc.protocol import OllamaStatus

DEFAULT_OLLAMA_BASE_URL = "http://localhost:11434"
DEFAULT_TARGET_MODEL = "qwen3.5:9b"
DEFAULT_TIMEOUT_SEC = 3.0


def _default_fetch_tags(url: str, timeout_sec: float) -> bytes:
    req = urllib.request.Request(url, method="GET", headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout_sec) as response:
        return response.read()


def check_ollama_availability(
    base_url: str | None = None,
    target_model: str | None = None,
    timeout_sec: float | None = None,
    fetcher: Callable[[str, float], bytes] | None = None,
) -> OllamaStatus:
    """Check whether local Ollama is reachable and the target model is installed.

    Does not pull models or execute inference.
    """
    resolved_url = (base_url or os.getenv("NOVA_OLLAMA_BASE_URL") or DEFAULT_OLLAMA_BASE_URL).rstrip("/")
    resolved_model = target_model or os.getenv("NOVA_OLLAMA_MODEL") or DEFAULT_TARGET_MODEL
    if timeout_sec is None:
        env_timeout = os.getenv("NOVA_OLLAMA_TIMEOUT_SEC")
        resolved_timeout = float(env_timeout) if env_timeout else DEFAULT_TIMEOUT_SEC
    else:
        resolved_timeout = timeout_sec

    fetch = fetcher or _default_fetch_tags
    tags_url = f"{resolved_url}/api/tags"

    try:
        raw_body = fetch(tags_url, resolved_timeout)
        parsed = json.loads(raw_body.decode("utf-8"))
        models_raw = parsed.get("models", [])
        if not isinstance(models_raw, list):
            raise ValueError("Expected 'models' list in /api/tags response.")

        installed: list[str] = []
        for entry in models_raw:
            if isinstance(entry, dict):
                name = entry.get("name") or entry.get("model")
                if isinstance(name, str) and name:
                    installed.append(name)

        return OllamaStatus(
            reachable=True,
            base_url=resolved_url,
            target_model=resolved_model,
            target_model_installed=resolved_model in installed,
            installed_models=installed,
            error=None,
        )
    except urllib.error.HTTPError as exc:
        return OllamaStatus(
            reachable=False,
            base_url=resolved_url,
            target_model=resolved_model,
            target_model_installed=False,
            error=f"Ollama HTTP {exc.code}: {exc.reason}",
        )
    except urllib.error.URLError as exc:
        return OllamaStatus(
            reachable=False,
            base_url=resolved_url,
            target_model=resolved_model,
            target_model_installed=False,
            error=f"Ollama unreachable: {exc.reason}",
        )
    except Exception as exc:  # noqa: BLE001 - intentional safe boundary for health reporting
        return OllamaStatus(
            reachable=False,
            base_url=resolved_url,
            target_model=resolved_model,
            target_model_installed=False,
            error=f"Ollama health check failed: {exc}",
        )
