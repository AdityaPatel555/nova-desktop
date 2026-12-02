"""Local wake-word provider interface and honest Apache-2.0 custom openWakeWord adapter."""

from __future__ import annotations

import logging
import os
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import numpy as np

from nova.security.policy import FILE_ATTRIBUTE_REPARSE_POINT

logger = logging.getLogger("nova.voice.wake")

DEFAULT_WAKE_PHRASE = "Hey NOVA"
_MAX_WAKE_MODEL_BYTES = 64 * 1024 * 1024


class WakeWordUnavailableError(Exception):
    """Raised when wake-word activation is requested without a verified compliant local model."""


@dataclass(frozen=True)
class WakeWordStatus:
    available: bool
    enabled: bool
    running: bool
    phrase: str
    provider: str
    license_status: str
    reason: str


class WakeWordProvider(Protocol):
    def status(self) -> WakeWordStatus: ...
    def configure(self, *, enabled: bool, model_path: str | None = None) -> WakeWordStatus: ...
    def process_pcm16k_frame(self, pcm_16k: np.ndarray) -> float | None: ...
    def stop(self) -> None: ...


class OpenWakeWordAdapter:
    """Custom ONNX wake-word lifecycle adapter that never fakes detection or ships unlicensed weights."""

    def __init__(self, *, threshold: float = 0.55) -> None:
        self._threshold = threshold
        self._enabled = False
        self._running = False
        self._model_path: Path | None = None
        self._model: object | None = None
        self._reason = (
            "No Apache-2.0 compatible 'Hey NOVA' custom ONNX model is bundled or configured; "
            "bundled openWakeWord releases do not include 'Hey NOVA'. Push-to-talk and global shortcut are active."
        )

    def _validate_custom_model(self, raw_path: str) -> Path:
        candidate = Path(raw_path.strip())
        if not candidate.is_absolute() or candidate.suffix.lower() != ".onnx":
            raise WakeWordUnavailableError(
                "Custom wake-word model must be an absolute path to a local '.onnx' model file."
            )
        if not candidate.exists() or not candidate.is_file():
            raise WakeWordUnavailableError(f"Custom wake-word model '{candidate}' does not exist.")
        st = os.lstat(candidate)
        attrs = getattr(st, "st_file_attributes", 0)
        if stat.S_ISLNK(st.st_mode) or (attrs & FILE_ATTRIBUTE_REPARSE_POINT):
            raise WakeWordUnavailableError("Refusing symlink or reparse-point wake-word model file.")
        if st.st_size <= 0 or st.st_size > _MAX_WAKE_MODEL_BYTES:
            raise WakeWordUnavailableError("Custom wake-word model size is invalid or exceeds 64 MiB.")
        return candidate.resolve()

    def configure(self, *, enabled: bool, model_path: str | None = None) -> WakeWordStatus:
        if not enabled:
            self.stop()
            self._enabled = False
            if model_path:
                self._model_path = Path(model_path)
            return self.status()

        resolved_path = model_path.strip() if model_path else (str(self._model_path) if self._model_path else "")
        if not resolved_path:
            self._enabled = False
            self._running = False
            raise WakeWordUnavailableError(self._reason)

        valid_path = self._validate_custom_model(resolved_path)
        try:
            from openwakeword.model import Model as OwwModel

            self._model = OwwModel(
                wakeword_models=[str(valid_path)],
                inference_framework="onnx",
            )
        except Exception as exc:  # noqa: BLE001
            self._model = None
            self._enabled = False
            self._running = False
            raise WakeWordUnavailableError(
                f"Failed to initialize custom openWakeWord ONNX model '{valid_path.name}': {exc}"
            ) from exc

        self._model_path = valid_path
        self._enabled = True
        self._running = True
        self._reason = f"Custom local ONNX wake-word model loaded ({valid_path.name})."
        return self.status()

    def process_pcm16k_frame(self, pcm_16k: np.ndarray) -> float | None:
        if not self._running or self._model is None or len(pcm_16k) == 0:
            return None
        int16_frame = (np.clip(pcm_16k, -1.0, 1.0) * 32767.0).astype(np.int16)
        preds = self._model.predict(int16_frame)  # type: ignore[attr-defined]
        if isinstance(preds, dict) and preds:
            score = max(float(v) for v in preds.values())
            if score >= self._threshold:
                return score
        return None

    def stop(self) -> None:
        self._running = False
        self._model = None

    def status(self) -> WakeWordStatus:
        avail = self._model_path is not None and self._model is not None
        return WakeWordStatus(
            available=avail,
            enabled=self._enabled,
            running=self._running,
            phrase=DEFAULT_WAKE_PHRASE,
            provider="openwakeword_onnx",
            license_status=(
                "user_supplied_custom_onnx"
                if avail
                else "unbundled_model_license_gate"
            ),
            reason=self._reason,
        )
