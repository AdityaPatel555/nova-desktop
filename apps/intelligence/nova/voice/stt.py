"""Local faster-whisper CTranslate2 CPU INT8 speech-to-text engine."""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import numpy as np
from faster_whisper import WhisperModel

from nova.models.provider import CancellationToken
from nova.voice.audio_devices import MAX_CAPTURE_SAMPLES, TARGET_CAPTURE_SAMPLE_RATE, compute_rms
from nova.voice.paths import ALLOWED_STT_MODELS, resolve_stt_model_path

logger = logging.getLogger("nova.voice.stt")

PartialTranscriptCallback = Callable[[str, float], None]


class SttError(Exception):
    """Raised when local STT model loading or transcription fails."""


@dataclass(frozen=True)
class TranscriptionResult:
    text: str
    language: str
    duration_ms: float
    audio_duration_ms: float
    model: str


def _find_cached_snapshot(model_dir: Path) -> Path | None:
    if not model_dir.exists():
        return None
    if (model_dir / "model.bin").exists():
        return model_dir
    for p in model_dir.rglob("model.bin"):
        if p.is_file():
            return p.parent
    return None


class SttEngine:
    """Offline faster-whisper CPU INT8 adapter with format validation, partial events, and buffer wiping."""

    def __init__(
        self,
        *,
        models_root: Path | None = None,
        cpu_threads: int = 4,
        allow_download: bool = False,
    ) -> None:
        self._models_root = models_root
        self._cpu_threads = max(1, min(8, cpu_threads))
        self._allow_download = allow_download
        self._lock = threading.Lock()
        self._loaded_name: str | None = None
        self._model: Any = None

    def ensure_loaded(self, model_name: str) -> float:
        if model_name not in ALLOWED_STT_MODELS:
            raise SttError(f"Unsupported STT model '{model_name}'. Allowed: {', '.join(ALLOWED_STT_MODELS)}.")

        with self._lock:
            if self._model is not None and self._loaded_name == model_name:
                return 0.0
            self._model = None
            self._loaded_name = None

            model_dir = resolve_stt_model_path(model_name, self._models_root)
            local_snapshot = _find_cached_snapshot(model_dir)
            if local_snapshot is None and not self._allow_download:
                raise SttError(
                    f"Local STT model '{model_name}' not found under '{model_dir}'. "
                    "Stage the MIT-licensed faster-whisper files or configure NOVA_MODELS_DIR."
                )

            t0 = time.perf_counter()
            target = str(local_snapshot) if local_snapshot is not None else model_name
            kwargs: dict[str, Any] = {
                "device": "cpu",
                "compute_type": "int8",
                "cpu_threads": self._cpu_threads,
                "local_files_only": local_snapshot is not None or not self._allow_download,
            }
            if local_snapshot is None:
                model_dir.mkdir(parents=True, exist_ok=True)
                kwargs["download_root"] = str(model_dir)
            self._model = WhisperModel(target, **kwargs)
            self._loaded_name = model_name
            return round((time.perf_counter() - t0) * 1000.0, 1)

    def unload(self) -> None:
        with self._lock:
            self._model = None
            self._loaded_name = None

    def transcribe(
        self,
        audio_pcm_16k: np.ndarray,
        *,
        model_name: str = "small.en",
        language: str = "en",
        cancel_token: CancellationToken | None = None,
        on_partial: PartialTranscriptCallback | None = None,
    ) -> TranscriptionResult:
        token = cancel_token or CancellationToken()
        pcm = np.asarray(audio_pcm_16k, dtype=np.float32).reshape(-1)
        try:
            if len(pcm) == 0:
                raise SttError("Captured audio buffer is empty.")
            if not np.all(np.isfinite(pcm)):
                raise SttError("Captured audio buffer contains non-finite PCM samples.")
            if len(pcm) > MAX_CAPTURE_SAMPLES:
                raise SttError(
                    f"Audio length ({len(pcm)} samples) exceeds bounded capture ceiling ({MAX_CAPTURE_SAMPLES})."
                )
            audio_duration_ms = round((len(pcm) / TARGET_CAPTURE_SAMPLE_RATE) * 1000.0, 1)
            if audio_duration_ms < 180.0:
                return TranscriptionResult(
                    text="",
                    language=language,
                    duration_ms=0.0,
                    audio_duration_ms=audio_duration_ms,
                    model=model_name,
                )

            rms = compute_rms(pcm)
            peak = float(np.max(np.abs(pcm)))
            if rms < 1e-4 and peak < 1e-3:
                return TranscriptionResult(
                    text="",
                    language=language,
                    duration_ms=0.0,
                    audio_duration_ms=audio_duration_ms,
                    model=model_name,
                )

            np.clip(pcm, -1.0, 1.0, out=pcm)
            if token.cancelled:
                raise SttError("Transcription cancelled before inference.")

            self.ensure_loaded(model_name)
            with self._lock:
                model = self._model
            if model is None:
                raise SttError("STT model is not loaded.")

            t0 = time.perf_counter()
            lang_arg = None if (language == "auto" or model_name.endswith(".en")) else language
            segments, info = model.transcribe(
                pcm,
                language=lang_arg,
                beam_size=1,
                vad_filter=False,
            )
            parts: list[str] = []
            for seg in segments:
                if token.cancelled:
                    raise SttError("Transcription cancelled by user.")
                piece = str(getattr(seg, "text", "") or "").strip()
                if piece:
                    parts.append(piece)
                    if on_partial is not None:
                        on_partial(" ".join(parts), round((time.perf_counter() - t0) * 1000.0, 1))

            text = " ".join(parts).strip()
            detected_lang = str(getattr(info, "language", language) or language)
            return TranscriptionResult(
                text=text,
                language=detected_lang,
                duration_ms=round((time.perf_counter() - t0) * 1000.0, 1),
                audio_duration_ms=audio_duration_ms,
                model=model_name,
            )
        finally:
            try:
                pcm.fill(0)
            except Exception:  # noqa: BLE001
                pass
