"""Local Ollama connectivity, inspection, and streaming chat adapter."""

from __future__ import annotations

import http.client
import json
import os
import socket
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable, Iterator

from nova.ipc.protocol import ErrorCode, ModelInspection, OllamaStatus
from nova.models.provider import CancellationToken, ChatRequest, ProviderError, StreamChunk

DEFAULT_OLLAMA_BASE_URL = "http://localhost:11434"
DEFAULT_TARGET_MODEL = "qwen3.5:9b"
DEFAULT_TIMEOUT_SEC = 3.0
DEFAULT_CHAT_TIMEOUT_SEC = 60.0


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


def inspect_ollama_model(
    base_url: str,
    model: str,
    timeout_sec: float = DEFAULT_TIMEOUT_SEC,
) -> ModelInspection | None:
    """Query POST /api/show for model metadata and capabilities."""
    show_url = f"{base_url.rstrip('/')}/api/show"
    body = json.dumps({"name": model}).encode("utf-8")
    req = urllib.request.Request(
        show_url,
        data=body,
        method="POST",
        headers={"Content-Type": "application/json", "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as response:
            parsed = json.loads(response.read().decode("utf-8"))
    except Exception:  # noqa: BLE001 - best-effort metadata inspection
        return None

    details = parsed.get("details") if isinstance(parsed.get("details"), dict) else {}
    capabilities = parsed.get("capabilities")
    cap_list = [str(c) for c in capabilities] if isinstance(capabilities, list) else []
    model_info = parsed.get("model_info") if isinstance(parsed.get("model_info"), dict) else {}

    declared_ctx: int | None = None
    for k, v in model_info.items():
        if k.endswith(".context_length") and isinstance(v, int):
            declared_ctx = v
            break

    license_raw = parsed.get("license")
    license_hint = None
    if isinstance(license_raw, str) and license_raw.strip():
        license_hint = license_raw.strip().splitlines()[0][:120]

    return ModelInspection(
        model=model,
        family=details.get("family"),
        parameter_size=details.get("parameter_size"),
        quantization_level=details.get("quantization_level"),
        capabilities=cap_list,
        declared_context_length=declared_ctx,
        license_hint=license_hint,
    )


def _open_http_connection(base_url: str, timeout_sec: float) -> tuple[http.client.HTTPConnection, str]:
    parsed = urllib.parse.urlsplit(base_url)
    host = parsed.hostname or "localhost"
    if parsed.scheme == "https":
        port = parsed.port or 443
        conn: http.client.HTTPConnection = http.client.HTTPSConnection(host, port, timeout=timeout_sec)
    else:
        port = parsed.port or 11434
        conn = http.client.HTTPConnection(host, port, timeout=timeout_sec)
    base_path = parsed.path.rstrip("/")
    return conn, f"{base_path}/api/chat"


class OllamaProvider:
    """Streaming Ollama /api/chat provider with explicit cancellation and thinking separation."""

    def __init__(self, *, connection_factory: Callable[[str, float], tuple[Any, str]] | None = None) -> None:
        self._connection_factory = connection_factory or _open_http_connection

    def health_check(
        self,
        host: str | None = None,
        target_model: str | None = None,
    ) -> OllamaStatus:
        return check_ollama_availability(base_url=host, target_model=target_model)

    def inspect_model(self, host: str, model: str) -> ModelInspection | None:
        return inspect_ollama_model(host, model)

    def stream_chat(
        self,
        request: ChatRequest,
        cancel_token: CancellationToken,
    ) -> Iterator[StreamChunk]:
        env_timeout = os.getenv("NOVA_OLLAMA_CHAT_TIMEOUT_SEC")
        timeout_sec = float(env_timeout) if env_timeout else request.timeout_sec

        options: dict[str, Any] = {
            "num_ctx": request.context_length,
            "temperature": request.temperature,
        }
        if request.max_tokens is not None:
            options["num_predict"] = request.max_tokens

        payload: dict[str, Any] = {
            "model": request.model,
            "stream": True,
            "think": request.thinking_enabled,
            "keep_alive": request.keep_alive,
            "options": options,
            "messages": [msg.to_ollama_dict() for msg in request.messages],
        }
        if request.tools:
            payload["tools"] = request.tools
        if request.format_schema is not None:
            payload["format"] = request.format_schema

        encoded_payload = json.dumps(payload).encode("utf-8")
        conn, path = self._connection_factory(request.host, timeout_sec)

        def _abort() -> None:
            sock = getattr(conn, "sock", None)
            if sock is not None:
                try:
                    sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass

        cancel_token.add_abort_hook(_abort)

        try:
            if cancel_token.cancelled:
                return

            conn.request(
                "POST",
                path,
                body=encoded_payload,
                headers={"Content-Type": "application/json", "Accept": "application/x-ndjson"},
            )
            resp = conn.getresponse()

            if resp.status >= 400:
                err_body = resp.read(4096).decode("utf-8", errors="replace")
                lower_body = err_body.lower()
                if resp.status == 404 or "not found" in lower_body:
                    raise ProviderError(
                        ErrorCode.MODEL_NOT_FOUND,
                        f"Ollama model '{request.model}' is not installed or unavailable ({err_body.strip() or resp.reason}).",
                        retryable=False,
                    )
                raise ProviderError(
                    ErrorCode.INTERNAL_ERROR,
                    f"Ollama returned HTTP {resp.status}: {err_body.strip() or resp.reason}",
                    retryable=resp.status >= 500,
                )

            saw_done = False
            while not cancel_token.cancelled:
                raw_line = resp.readline()
                if not raw_line:
                    break
                text = raw_line.decode("utf-8", errors="replace").strip()
                if not text:
                    continue

                try:
                    chunk = json.loads(text)
                except json.JSONDecodeError as exc:
                    raise ProviderError(
                        ErrorCode.OLLAMA_MALFORMED_RESPONSE,
                        f"Malformed JSON chunk from Ollama: {exc.msg}",
                        retryable=False,
                    ) from exc

                if not isinstance(chunk, dict):
                    raise ProviderError(
                        ErrorCode.OLLAMA_MALFORMED_RESPONSE,
                        "Expected JSON object chunk from Ollama.",
                        retryable=False,
                    )

                if chunk.get("error"):
                    err_text = str(chunk["error"])
                    code = (
                        ErrorCode.MODEL_NOT_FOUND
                        if "not found" in err_text.lower()
                        else ErrorCode.INTERNAL_ERROR
                    )
                    raise ProviderError(code, err_text, retryable=False)

                msg = chunk.get("message") or {}
                if not isinstance(msg, dict):
                    msg = {}

                content = str(msg.get("content") or "")
                thinking = str(msg.get("thinking") or "")
                tool_calls = msg.get("tool_calls") or []
                if not isinstance(tool_calls, list):
                    tool_calls = []

                done = bool(chunk.get("done", False))
                prompt_tokens = chunk.get("prompt_eval_count")
                completion_tokens = chunk.get("eval_count")
                total_ns = chunk.get("total_duration")
                total_ms = round(float(total_ns) / 1_000_000.0, 2) if isinstance(total_ns, (int, float)) else None

                # Never forward raw internal 'thinking' text into user-facing delta content.
                if thinking and not content and not done:
                    yield StreamChunk(delta="", phase="reasoning", done=False)
                    continue

                if content or done or tool_calls:
                    yield StreamChunk(
                        delta=content,
                        phase="responding",
                        done=done,
                        prompt_tokens=prompt_tokens if isinstance(prompt_tokens, int) else None,
                        completion_tokens=completion_tokens if isinstance(completion_tokens, int) else None,
                        total_duration_ms=total_ms,
                        tool_calls=tool_calls,
                    )

                if done:
                    saw_done = True
                    break

            if not cancel_token.cancelled and not saw_done:
                raise ProviderError(
                    ErrorCode.STREAM_INTERRUPTED,
                    "Ollama stream closed before completion.",
                    retryable=True,
                )

        except ProviderError:
            raise
        except (TimeoutError, socket.timeout) as exc:
            if cancel_token.cancelled:
                return
            raise ProviderError(
                ErrorCode.GENERATION_TIMEOUT,
                f"Ollama generation timed out after {timeout_sec}s.",
                retryable=True,
            ) from exc
        except (OSError, http.client.HTTPException) as exc:
            if cancel_token.cancelled:
                return
            raise ProviderError(
                ErrorCode.OLLAMA_UNREACHABLE,
                f"Failed to communicate with Ollama at {request.host}: {exc}",
                retryable=True,
            ) from exc
        finally:
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass
