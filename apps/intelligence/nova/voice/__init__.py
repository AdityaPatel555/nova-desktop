"""NOVA M4 local voice interaction package (audio devices, STT, TTS, wake-word, and state machine)."""

from nova.voice.paths import (
    ALLOWED_STT_MODELS,
    DEFAULT_STT_MODEL,
    DEFAULT_TTS_MODEL_FILE,
    DEFAULT_TTS_VOICE,
    DEFAULT_TTS_VOICES_FILE,
    MODEL_LICENSE_INVENTORY,
    resolve_models_root_dir,
    resolve_stt_model_path,
    resolve_tts_asset_paths,
)
from nova.voice.state_machine import (
    MicrophoneStatus,
    VoiceState,
    VoiceStateMachine,
    VoiceStateSnapshot,
    VoiceTransitionError,
)

__all__ = [
    "ALLOWED_STT_MODELS",
    "DEFAULT_STT_MODEL",
    "DEFAULT_TTS_MODEL_FILE",
    "DEFAULT_TTS_VOICE",
    "DEFAULT_TTS_VOICES_FILE",
    "MODEL_LICENSE_INVENTORY",
    "MicrophoneStatus",
    "VoiceState",
    "VoiceStateMachine",
    "VoiceStateSnapshot",
    "VoiceTransitionError",
    "resolve_models_root_dir",
    "resolve_stt_model_path",
    "resolve_tts_asset_paths",
]
