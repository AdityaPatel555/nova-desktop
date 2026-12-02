"""Local model directory resolution and explicit OSS license inventory for M4 voice assets."""

from __future__ import annotations

import os
from pathlib import Path

from nova.storage.keyring_dpapi import resolve_default_data_dir

ALLOWED_STT_MODELS = ("tiny.en", "base.en", "small.en", "base", "small")
DEFAULT_STT_MODEL = "small.en"
DEFAULT_TTS_MODEL_FILE = "kokoro-v1.0.int8.onnx"
DEFAULT_TTS_VOICES_FILE = "voices-v1.0.bin"
DEFAULT_TTS_VOICE = "af_heart"

MODEL_LICENSE_INVENTORY: dict[str, dict[str, str]] = {
    "faster-whisper": {
        "package_license": "MIT",
        "weights_license": "MIT (OpenAI Whisper / Systran CTranslate2)",
        "recommended_default": "small.en (CPU INT8, ~464 MB disk, ~308 MB RSS delta)",
    },
    "kokoro-onnx": {
        "package_license": "MIT (thewh1teagle/kokoro-onnx)",
        "weights_license": "Apache-2.0 (hexgrad/Kokoro-82M + voices-v1.0.bin)",
        "recommended_default": "kokoro-v1.0.int8.onnx (~88 MB model + ~27 MB voices, CPUExecutionProvider)",
    },
    "openwakeword": {
        "package_license": "Apache-2.0 (openwakeword framework)",
        "weights_license": "Pretrained v0.5.1 models vary and contain no 'Hey NOVA' phrase model; custom verified Apache-2.0 ONNX model required before enabling wake detection.",
        "recommended_default": "Disabled unless user provides a verified local custom ONNX model; push-to-talk + global shortcut primary.",
    },
}


def resolve_models_root_dir() -> Path:
    """Resolve local offline speech model storage directory outside Git workspace."""
    override = os.getenv("NOVA_MODELS_DIR", "").strip()
    if override:
        return Path(override)
    data_override = os.getenv("NOVA_DATA_DIR", "").strip()
    if data_override:
        return Path(data_override) / "models"
    return resolve_default_data_dir().parent / "models"


def resolve_stt_model_path(model_name: str, models_root: Path | None = None) -> Path:
    root = models_root or resolve_models_root_dir()
    return root / "stt" / model_name


def resolve_tts_asset_paths(models_root: Path | None = None) -> tuple[Path, Path]:
    root = models_root or resolve_models_root_dir()
    tts_dir = root / "tts"
    return tts_dir / DEFAULT_TTS_MODEL_FILE, tts_dir / DEFAULT_TTS_VOICES_FILE
