"""Strict thread-safe voice interaction state machine and privacy/epoch guards."""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Literal

VoiceState = Literal[
    "idle",
    "wake_listening",
    "recording",
    "transcribing",
    "thinking",
    "speaking",
    "interrupted",
    "cancelled",
    "error",
]

MicrophoneStatus = Literal[
    "off",
    "wake_listening",
    "recording",
    "processing",
    "speaking",
    "error",
]

_VALID_TRANSITIONS: dict[VoiceState, frozenset[VoiceState]] = {
    "idle": frozenset({"wake_listening", "recording", "thinking", "speaking", "error", "idle"}),
    "wake_listening": frozenset({"idle", "recording", "speaking", "cancelled", "error"}),
    "recording": frozenset({"transcribing", "cancelled", "interrupted", "error", "idle"}),
    "transcribing": frozenset({"thinking", "idle", "cancelled", "interrupted", "error", "speaking"}),
    "thinking": frozenset({"speaking", "idle", "cancelled", "interrupted", "error"}),
    "speaking": frozenset({"idle", "wake_listening", "interrupted", "cancelled", "error", "recording"}),
    "interrupted": frozenset({"idle", "wake_listening", "recording", "error"}),
    "cancelled": frozenset({"idle", "wake_listening", "recording", "error"}),
    "error": frozenset({"idle", "wake_listening", "recording", "speaking", "error"}),
}


class VoiceTransitionError(Exception):
    """Raised when an invalid or unsafe voice state transition is requested."""


@dataclass(frozen=True)
class VoiceStateSnapshot:
    state: VoiceState
    microphone_status: MicrophoneStatus
    epoch: int
    active_recording_id: str | None
    active_speech_id: str | None
    active_task_id: str | None
    active_session_id: str | None
    last_error: str | None


class VoiceStateMachine:
    """Guards voice lifecycle transitions, single-mic ownership, emergency stop, and epoch staleness."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._state: VoiceState = "idle"
        self._microphone_enabled = False
        self._wake_word_enabled = False
        self._voice_enabled = True
        self._emergency_stop = False
        self._epoch = 1
        self._active_recording_id: str | None = None
        self._active_speech_id: str | None = None
        self._active_task_id: str | None = None
        self._active_session_id: str | None = None
        self._last_error: str | None = None

    def set_policy_flags(
        self,
        *,
        voice_enabled: bool | None = None,
        microphone_enabled: bool | None = None,
        wake_word_enabled: bool | None = None,
        emergency_stop: bool | None = None,
    ) -> VoiceStateSnapshot:
        with self._lock:
            if voice_enabled is not None:
                self._voice_enabled = voice_enabled
            if microphone_enabled is not None:
                self._microphone_enabled = microphone_enabled
            if wake_word_enabled is not None:
                self._wake_word_enabled = wake_word_enabled
            if emergency_stop is not None:
                self._emergency_stop = emergency_stop
                if emergency_stop:
                    self._epoch += 1
                    self._active_recording_id = None
                    self._active_speech_id = None
                    self._active_task_id = None
                    self._active_session_id = None
                    self._state = "cancelled" if self._state != "idle" else "idle"
            if not self._voice_enabled or not self._microphone_enabled:
                self._wake_word_enabled = False
                if self._state in ("wake_listening", "recording"):
                    self._epoch += 1
                    self._active_recording_id = None
                    self._state = "idle"
            return self._snapshot_locked()

    def _compute_mic_status_locked(self) -> MicrophoneStatus:
        if self._state == "error":
            return "error"
        if not self._voice_enabled or not self._microphone_enabled or self._emergency_stop:
            return "off"
        if self._state == "recording":
            return "recording"
        if self._state in ("transcribing", "thinking"):
            return "processing"
        if self._state == "speaking":
            return "speaking"
        if self._state == "wake_listening":
            return "wake_listening"
        return "off"

    def _snapshot_locked(self) -> VoiceStateSnapshot:
        return VoiceStateSnapshot(
            state=self._state,
            microphone_status=self._compute_mic_status_locked(),
            epoch=self._epoch,
            active_recording_id=self._active_recording_id,
            active_speech_id=self._active_speech_id,
            active_task_id=self._active_task_id,
            active_session_id=self._active_session_id,
            last_error=self._last_error,
        )

    def snapshot(self) -> VoiceStateSnapshot:
        with self._lock:
            return self._snapshot_locked()

    def is_epoch_current(self, epoch: int) -> bool:
        with self._lock:
            return epoch == self._epoch and not self._emergency_stop

    def begin_recording(self, recording_id: str) -> VoiceStateSnapshot:
        with self._lock:
            if not self._voice_enabled:
                raise VoiceTransitionError("Voice features are disabled in settings.")
            if self._emergency_stop:
                raise VoiceTransitionError("Emergency stop is active; microphone capture blocked.")
            if not self._microphone_enabled:
                raise VoiceTransitionError("Microphone is disabled by user privacy setting.")
            if self._active_recording_id is not None or self._state == "recording":
                raise VoiceTransitionError("A microphone recording session is already active.")
            if self._state == "transcribing":
                raise VoiceTransitionError("Wait for active transcription to finish or cancel it first.")
            if "recording" not in _VALID_TRANSITIONS.get(self._state, frozenset()):
                raise VoiceTransitionError(f"Cannot start recording from state '{self._state}'.")
            self._epoch += 1
            self._active_speech_id = None
            self._active_recording_id = recording_id
            self._last_error = None
            self._state = "recording"
            return self._snapshot_locked()

    def begin_transcribing(self, recording_id: str, epoch: int) -> VoiceStateSnapshot:
        with self._lock:
            if epoch != self._epoch or self._active_recording_id != recording_id:
                raise VoiceTransitionError("Stale recording cannot enter transcribing state.")
            if self._emergency_stop:
                raise VoiceTransitionError("Emergency stop prevented transcription.")
            self._state = "transcribing"
            return self._snapshot_locked()

    def begin_thinking(self, *, epoch: int, task_id: str | None = None, session_id: str | None = None) -> VoiceStateSnapshot:
        with self._lock:
            if epoch != self._epoch or self._emergency_stop:
                raise VoiceTransitionError("Stale or emergency-stopped epoch cannot enter thinking state.")
            if "thinking" not in _VALID_TRANSITIONS.get(self._state, frozenset()):
                raise VoiceTransitionError(f"Cannot transition from '{self._state}' to 'thinking'.")
            self._active_recording_id = None
            self._active_task_id = task_id
            self._active_session_id = session_id
            self._state = "thinking"
            return self._snapshot_locked()

    def begin_speaking(self, speech_id: str, *, expected_epoch: int | None = None) -> VoiceStateSnapshot:
        with self._lock:
            if not self._voice_enabled:
                raise VoiceTransitionError("Voice output is disabled in settings.")
            if self._emergency_stop:
                raise VoiceTransitionError("Emergency stop is active; speech playback blocked.")
            if expected_epoch is not None and expected_epoch != self._epoch:
                raise VoiceTransitionError("Refusing stale speech output after cancellation or interruption.")
            if "speaking" not in _VALID_TRANSITIONS.get(self._state, frozenset()):
                raise VoiceTransitionError(f"Cannot start speaking from state '{self._state}'.")
            self._epoch += 1
            self._active_speech_id = speech_id
            self._last_error = None
            self._state = "speaking"
            return self._snapshot_locked()

    def interrupt(self, reason: str = "user_interrupted") -> VoiceStateSnapshot:
        with self._lock:
            self._epoch += 1
            self._active_recording_id = None
            self._active_speech_id = None
            self._active_task_id = None
            self._active_session_id = None
            self._last_error = None if reason == "user_interrupted" else reason
            self._state = "interrupted"
            return self._snapshot_locked()

    def cancel(self) -> VoiceStateSnapshot:
        with self._lock:
            self._epoch += 1
            self._active_recording_id = None
            self._active_speech_id = None
            self._active_task_id = None
            self._active_session_id = None
            self._state = "cancelled"
            return self._snapshot_locked()

    def settle(self) -> VoiceStateSnapshot:
        with self._lock:
            self._active_recording_id = None
            self._active_speech_id = None
            self._active_task_id = None
            self._active_session_id = None
            if (
                self._voice_enabled
                and self._microphone_enabled
                and self._wake_word_enabled
                and not self._emergency_stop
            ):
                self._state = "wake_listening"
            else:
                self._state = "idle"
            return self._snapshot_locked()

    def fail(self, message: str) -> VoiceStateSnapshot:
        with self._lock:
            self._epoch += 1
            self._active_recording_id = None
            self._active_speech_id = None
            self._active_task_id = None
            self._active_session_id = None
            self._last_error = message
            self._state = "error"
            return self._snapshot_locked()
