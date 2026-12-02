"""Orchestrated local M4 voice service integrating audio capture, STT, TTS, wake-word, and M2/M3 dispatch."""

from __future__ import annotations

import logging
import threading
import time
import uuid
from typing import Any, Callable

import numpy as np

from nova.agent.engine import AgentEngine
from nova.chat.service import ChatService
from nova.ipc.protocol import AudioDeviceInfo, ErrorCode, VoicePreferences
from nova.models.provider import CancellationToken
from nova.storage.repository import NovaRepository
from nova.voice.audio_devices import (
    AudioBackend,
    AudioDeviceError,
    BoundedAudioCaptureSession,
    SoundDeviceBackend,
    compute_rms,
)
from nova.voice.paths import MODEL_LICENSE_INVENTORY
from nova.voice.state_machine import VoiceStateMachine, VoiceTransitionError
from nova.voice.stt import SttEngine, SttError
from nova.voice.tts import TtsEngine, TtsError, sanitize_text_for_speech
from nova.voice.wake_word import OpenWakeWordAdapter, WakeWordProvider, WakeWordUnavailableError

logger = logging.getLogger("nova.voice.service")

EmitCallback = Callable[[str, dict[str, Any], str | None], Any]


class VoiceService:
    """Single-owner local voice coordinator bridged to ChatService, AgentEngine, and IpcDispatcher."""

    def __init__(
        self,
        *,
        repo: NovaRepository,
        emit_event: EmitCallback,
        chat_service: ChatService,
        agent_engine: AgentEngine,
        audio_backend: AudioBackend | None = None,
        stt: SttEngine | None = None,
        tts: TtsEngine | None = None,
        wake_word: WakeWordProvider | None = None,
    ) -> None:
        self._repo = repo
        self._emit_event = emit_event
        self._chat_service = chat_service
        self._agent_engine = agent_engine
        self._audio: AudioBackend = audio_backend or SoundDeviceBackend()
        self._stt = stt or SttEngine()
        self._tts = tts or TtsEngine()
        self._wake: WakeWordProvider = wake_word or OpenWakeWordAdapter()

        self._lock = threading.Lock()
        self._sm = VoiceStateMachine()
        self._capture: BoundedAudioCaptureSession | None = None
        self._capture_meta: dict[str, Any] = {}
        self._capture_epoch: int = 0
        self._stt_cancel: CancellationToken | None = None
        self._tts_cancel: CancellationToken | None = None
        self._workers: list[threading.Thread] = []
        self._voice_bound_tasks: dict[str, tuple[str, str, int, str | None]] = {}
        self._voice_bound_sessions: dict[str, tuple[int, str | None]] = {}
        self._last_metrics: dict[str, Any] = {}
        self._last_device_signature: str | None = None

        prefs = self._repo.get_voice_preferences()
        # Privacy: never silently activate wake-word or microphone on startup unless user enables explicitly.
        if prefs.wake_word_enabled:
            prefs = self._repo.update_voice_preferences({"wake_word_enabled": False})
        self._sm.set_policy_flags(
            voice_enabled=prefs.voice_enabled,
            microphone_enabled=prefs.microphone_enabled,
            wake_word_enabled=False,
        )

    def _emit_state(self, previous_state: str, reason: str, correlation_id: str | None = None) -> dict[str, Any]:
        snap = self._sm.snapshot()
        payload = {
            "state": snap.state,
            "previous_state": previous_state,
            "microphone_status": snap.microphone_status,
            "epoch": snap.epoch,
            "reason": reason,
            "active_recording_id": snap.active_recording_id,
            "active_speech_id": snap.active_speech_id,
            "task_id": snap.active_task_id,
            "session_id": snap.active_session_id,
            "last_error": snap.last_error,
        }
        self._emit_event("voice.state.changed", payload, correlation_id)
        return payload

    def list_devices(self, correlation_id: str | None = None) -> dict[str, Any]:
        inputs, outputs = self._audio.list_devices()
        def_in = next((d for d in inputs if d.is_default), inputs[0] if inputs else None)
        def_out = next((d for d in outputs if d.is_default), outputs[0] if outputs else None)
        payload = {
            "inputs": [d.model_dump() for d in inputs],
            "outputs": [d.model_dump() for d in outputs],
            "default_input": def_in.model_dump() if def_in else None,
            "default_output": def_out.model_dump() if def_out else None,
        }
        sig = "|".join(f"{d.id}:{d.name}" for d in inputs + outputs)
        if sig != self._last_device_signature:
            self._last_device_signature = sig
            self._emit_event("voice.devices.updated", payload, correlation_id)
        return payload

    def get_status(self) -> dict[str, Any]:
        prefs = self._repo.get_voice_preferences()
        snap = self._sm.snapshot()
        wake_st = self._wake.status()
        return {
            "state": snap.state,
            "microphone_status": snap.microphone_status,
            "epoch": snap.epoch,
            "active_recording_id": snap.active_recording_id,
            "active_speech_id": snap.active_speech_id,
            "active_task_id": snap.active_task_id,
            "active_session_id": snap.active_session_id,
            "last_error": snap.last_error,
            "preferences": prefs.model_dump(),
            "tts_assets_ready": self._tts.assets_available(),
            "available_tts_voices": self._tts.list_voices()[:30],
            "wake_word": {
                "available": wake_st.available,
                "enabled": wake_st.enabled,
                "running": wake_st.running,
                "phrase": wake_st.phrase,
                "provider": wake_st.provider,
                "license_status": wake_st.license_status,
                "reason": wake_st.reason,
            },
            "licenses": MODEL_LICENSE_INVENTORY,
            "last_metrics": dict(self._last_metrics),
        }

    def configure_input(self, updates: dict[str, Any], correlation_id: str | None = None) -> dict[str, Any]:
        prev_state = self._sm.snapshot().state
        clean_updates = {k: v for k, v in updates.items() if v is not None}
        if clean_updates.get("microphone_enabled") is False or clean_updates.get("voice_enabled") is False:
            clean_updates["wake_word_enabled"] = False
            self.cancel_all_active(reason="microphone_disabled", settle=False, correlation_id=correlation_id)

        prefs = self._repo.update_voice_preferences(clean_updates)
        self._sm.set_policy_flags(
            voice_enabled=prefs.voice_enabled,
            microphone_enabled=prefs.microphone_enabled,
            wake_word_enabled=prefs.wake_word_enabled,
        )
        if not prefs.microphone_enabled or not prefs.voice_enabled:
            self._wake.stop()
        self._emit_state(prev_state, "input_configured", correlation_id)
        return self.get_status()

    def configure_output(self, updates: dict[str, Any], correlation_id: str | None = None) -> dict[str, Any]:
        clean_updates = {k: v for k, v in updates.items() if v is not None}
        self._repo.update_voice_preferences(clean_updates)
        return self.get_status()

    def configure_wake_word(
        self,
        *,
        enabled: bool,
        model_path: str | None = None,
        correlation_id: str | None = None,
    ) -> dict[str, Any]:
        prefs = self._repo.get_voice_preferences()
        prev_state = self._sm.snapshot().state
        if enabled and (not prefs.voice_enabled or not prefs.microphone_enabled):
            raise VoiceTransitionError("Enable voice and microphone access before enabling wake-word listening.")
        try:
            wake_st = self._wake.configure(enabled=enabled, model_path=model_path)
        except WakeWordUnavailableError:
            self._repo.update_voice_preferences({"wake_word_enabled": False})
            self._sm.set_policy_flags(wake_word_enabled=False)
            self._emit_state(prev_state, "wake_word_unavailable", correlation_id)
            raise
        self._repo.update_voice_preferences(
            {"wake_word_enabled": wake_st.enabled, "wake_word_model_path": model_path or prefs.wake_word_model_path}
        )
        self._sm.set_policy_flags(wake_word_enabled=wake_st.enabled)
        self._sm.settle()
        self._emit_state(prev_state, "wake_word_configured", correlation_id)
        return self.get_status()

    def start_recording(
        self,
        *,
        mode: str = "push_to_talk",
        route: str = "agent",
        auto_submit: bool = True,
        conversation_id: str | None = None,
        thinking_enabled: bool | None = None,
        correlation_id: str | None = None,
    ) -> dict[str, Any]:
        prefs = self._repo.get_voice_preferences()
        if self._agent_engine.emergency_stop_active:
            raise VoiceTransitionError("Emergency stop is active; microphone capture is blocked.")

        # Interrupt ongoing TTS if user starts a fresh voice capture intentionally
        self._stop_tts_locked_helper(reason="user_started_recording", settle=False)

        rec_id = f"rec_{uuid.uuid4().hex[:14]}"
        prev_state = self._sm.snapshot().state
        snap = self._sm.begin_recording(rec_id)
        epoch = snap.epoch

        def _on_auto_stop(stop_reason: str) -> None:
            try:
                cur = self._sm.snapshot()
                if cur.active_recording_id == rec_id and cur.epoch == epoch:
                    self.stop_recording(recording_id=rec_id, reason=stop_reason, correlation_id=correlation_id)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Auto-stop handler ignored error: %s", exc)

        session = BoundedAudioCaptureSession(
            backend=self._audio,
            device_id=prefs.input_device_id,
            max_duration_sec=prefs.max_record_sec,
            vad_silence_ms=prefs.vad_silence_ms,
            auto_stop_on_silence=(mode == "utterance"),
            on_silence_detected=lambda: _on_auto_stop("vad_silence"),
            on_max_duration=lambda: _on_auto_stop("max_duration_reached"),
        )
        try:
            dev_info = session.start()
        except AudioDeviceError as exc:
            session.abort_and_wipe()
            self._sm.fail(str(exc))
            self._emit_event("voice.error", {"error_code": ErrorCode.AUDIO_DEVICE_ERROR, "message": str(exc), "recoverable": True}, correlation_id)
            self._emit_state(snap.state, "audio_open_failed", correlation_id)
            raise

        with self._lock:
            self._capture = session
            self._capture_epoch = epoch
            self._capture_meta = {
                "recording_id": rec_id,
                "mode": mode,
                "route": route,
                "auto_submit": auto_submit,
                "conversation_id": conversation_id,
                "thinking_enabled": thinking_enabled,
                "correlation_id": correlation_id,
                "stt_model": prefs.stt_model,
                "stt_language": prefs.stt_language,
            }

        self._emit_state(prev_state, "recording_started", correlation_id)
        self._emit_event(
            "voice.recording.started",
            {
                "recording_id": rec_id,
                "input_device": dev_info.name,
                "sample_rate": 16_000,
                "mode": mode,
                "max_duration_sec": prefs.max_record_sec,
            },
            correlation_id,
        )
        return {"recording_id": rec_id, "epoch": epoch, "input_device": dev_info.model_dump(), "state": snap.state}

    def stop_recording(
        self,
        *,
        recording_id: str | None = None,
        reason: str = "user_stopped",
        correlation_id: str | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            session = self._capture
            meta = dict(self._capture_meta)
            epoch = self._capture_epoch
            if session is None:
                raise VoiceTransitionError("No active microphone recording session to stop.")
            active_id = str(meta["recording_id"])
            if recording_id is not None and recording_id != active_id:
                raise VoiceTransitionError(f"Recording '{recording_id}' does not match active session '{active_id}'.")
            self._capture = None
            self._capture_meta = {}

        pcm_16k, audio_dur_ms = session.stop_and_take_pcm16k()
        prev_state = self._sm.snapshot().state
        try:
            self._sm.begin_transcribing(active_id, epoch)
        except VoiceTransitionError:
            pcm_16k.fill(0)
            raise

        self._emit_event(
            "voice.recording.stopped",
            {
                "recording_id": active_id,
                "duration_ms": audio_dur_ms,
                "sample_count": int(len(pcm_16k)),
                "reason": reason,
            },
            correlation_id,
        )
        self._emit_state(prev_state, reason, correlation_id)

        cancel_tok = CancellationToken()
        with self._lock:
            self._stt_cancel = cancel_tok

        worker = threading.Thread(
            target=self._run_transcription_worker,
            name=f"nova-stt-{active_id[:10]}",
            kwargs={
                "recording_id": active_id,
                "epoch": epoch,
                "pcm_16k": pcm_16k,
                "audio_dur_ms": audio_dur_ms,
                "meta": meta,
                "cancel_token": cancel_tok,
            },
            daemon=True,
        )
        self._track_worker(worker)
        worker.start()
        return {"recording_id": active_id, "audio_duration_ms": audio_dur_ms, "transcribing": True}

    def _run_transcription_worker(
        self,
        *,
        recording_id: str,
        epoch: int,
        pcm_16k: np.ndarray,
        audio_dur_ms: float,
        meta: dict[str, Any],
        cancel_token: CancellationToken,
    ) -> None:
        corr = meta.get("correlation_id")
        try:
            res = self._stt.transcribe(
                pcm_16k,
                model_name=str(meta.get("stt_model", "small.en")),
                language=str(meta.get("stt_language", "en")),
                cancel_token=cancel_token,
                on_partial=lambda partial, ms: (
                    self._emit_event(
                        "voice.transcription.partial",
                        {"recording_id": recording_id, "text": partial, "elapsed_ms": ms},
                        corr,
                    )
                    if self._sm.is_epoch_current(epoch) and not cancel_token.cancelled
                    else None
                ),
            )
        except SttError as exc:
            if cancel_token.cancelled or not self._sm.is_epoch_current(epoch):
                self._emit_event(
                    "voice.transcription.failed",
                    {"recording_id": recording_id, "error_code": ErrorCode.CANCELLED, "error_message": str(exc)},
                    corr,
                )
                return
            prev = self._sm.snapshot().state
            self._sm.fail(str(exc))
            self._emit_event(
                "voice.transcription.failed",
                {"recording_id": recording_id, "error_code": ErrorCode.STT_FAILED, "error_message": str(exc)},
                corr,
            )
            self._emit_state(prev, "transcription_failed", corr)
            return
        except Exception as exc:  # noqa: BLE001
            prev = self._sm.snapshot().state
            self._sm.fail(str(exc))
            self._emit_event(
                "voice.transcription.failed",
                {"recording_id": recording_id, "error_code": ErrorCode.STT_FAILED, "error_message": str(exc)},
                corr,
            )
            self._emit_state(prev, "transcription_error", corr)
            return
        finally:
            with self._lock:
                if self._stt_cancel is cancel_token:
                    self._stt_cancel = None

        if cancel_token.cancelled or not self._sm.is_epoch_current(epoch):
            return

        self._last_metrics["stt_duration_ms"] = res.duration_ms
        self._last_metrics["stt_audio_ms"] = res.audio_duration_ms
        self._last_metrics["stt_model"] = res.model

        self._emit_event(
            "voice.transcription.completed",
            {
                "recording_id": recording_id,
                "text": res.text,
                "language": res.language,
                "duration_ms": res.duration_ms,
                "audio_duration_ms": res.audio_duration_ms,
                "model": res.model,
            },
            corr,
        )

        clean_text = res.text.strip()
        if not clean_text or not meta.get("auto_submit", True) or meta.get("route") == "transcribe_only":
            prev = self._sm.snapshot().state
            self._sm.settle()
            self._emit_state(prev, "transcription_completed", corr)
            return

        route = str(meta.get("route", "agent"))
        conv_id = meta.get("conversation_id")
        thinking = meta.get("thinking_enabled")
        try:
            if route == "chat":
                sub = self._chat_service.submit(
                    conversation_id=conv_id,
                    content=clean_text,
                    thinking_enabled=thinking,
                    session_id=None,
                    correlation_id=corr,
                )
                sess_id = str(sub["session_id"])
                prev = self._sm.snapshot().state
                self._sm.begin_thinking(epoch=epoch, session_id=sess_id)
                with self._lock:
                    self._voice_bound_sessions[sess_id] = (epoch, corr)
                self._emit_state(prev, "submitted_to_chat", corr)
            else:
                settings = self._repo.get_model_settings()
                if conv_id is None:
                    conv = self._repo.create_conversation(
                        model=settings.model,
                        thinking_enabled=bool(thinking) if thinking is not None else settings.thinking_enabled,
                    )
                    target_conv_id = conv.id
                else:
                    target_conv_id = str(conv_id)
                _user_msg, assistant_msg = self._repo.create_turn_messages(
                    conversation_id=target_conv_id,
                    user_content=clean_text,
                    model=settings.model,
                )
                task = self._agent_engine.submit_task(
                    objective=clean_text,
                    conversation_id=target_conv_id,
                    thinking_enabled=thinking,
                    correlation_id=corr,
                )
                prev = self._sm.snapshot().state
                self._sm.begin_thinking(epoch=epoch, task_id=task.id)
                with self._lock:
                    self._voice_bound_tasks[task.id] = (target_conv_id, assistant_msg.id, epoch, corr)
                self._emit_state(prev, "submitted_to_agent", corr)
        except Exception as exc:  # noqa: BLE001
            prev = self._sm.snapshot().state
            self._sm.fail(str(exc))
            self._emit_event(
                "voice.error",
                {"error_code": ErrorCode.INTERNAL_ERROR, "message": str(exc), "recoverable": True},
                corr,
            )
            self._emit_state(prev, "voice_submit_failed", corr)

    def handle_service_event_for_voice(self, event_name: str, payload: dict[str, Any], correlation_id: str | None) -> None:
        """Bridge M2 conversation and M3 task terminal events into conversation history & optional TTS playback."""
        prefs = self._repo.get_voice_preferences()

        if event_name in ("conversation.completed", "conversation.failed", "conversation.cancelled"):
            sess_id = str(payload.get("session_id") or "")
            with self._lock:
                bound = self._voice_bound_sessions.pop(sess_id, None)
            if bound is None:
                return
            epoch, corr = bound
            if event_name == "conversation.completed":
                content = str(payload.get("content") or "").strip()
                if prefs.auto_speak_responses and prefs.voice_enabled and content and self._sm.is_epoch_current(epoch):
                    try:
                        self.speak_text(text=content, interrupt_existing=True, expected_epoch=epoch, correlation_id=corr or correlation_id)
                        return
                    except Exception as exc:  # noqa: BLE001
                        logger.warning("Auto-speak after chat completed failed: %s", exc)
            prev = self._sm.snapshot().state
            if self._sm.is_epoch_current(epoch):
                self._sm.settle()
                self._emit_state(prev, event_name, corr or correlation_id)
            return

        if event_name in ("task.completed", "task.failed", "task.cancelled"):
            tid = str(payload.get("task_id") or "")
            with self._lock:
                bound = self._voice_bound_tasks.pop(tid, None)
            if bound is None:
                return
            conv_id, assistant_msg_id, epoch, corr = bound
            if event_name == "task.completed":
                summary = str(payload.get("summary") or "Task completed.").strip()
                self._repo.finalize_assistant_message(
                    message_id=assistant_msg_id,
                    conversation_id=conv_id,
                    content=summary,
                    status="completed",
                )
                self._emit_event(
                    "voice.conversation.updated",
                    {"conversation_id": conv_id, "task_id": tid, "status": "completed"},
                    corr or correlation_id,
                )
                if prefs.auto_speak_responses and prefs.voice_enabled and summary and self._sm.is_epoch_current(epoch):
                    try:
                        self.speak_text(text=summary, interrupt_existing=True, expected_epoch=epoch, correlation_id=corr or correlation_id)
                        return
                    except Exception as exc:  # noqa: BLE001
                        logger.warning("Auto-speak after task completed failed: %s", exc)
            elif event_name == "task.failed":
                err_msg = str(payload.get("error_message") or "Task failed.")
                self._repo.finalize_assistant_message(
                    message_id=assistant_msg_id,
                    conversation_id=conv_id,
                    content=f"Task failed: {err_msg}",
                    status="failed",
                    error_message=err_msg,
                )
                self._emit_event(
                    "voice.conversation.updated",
                    {"conversation_id": conv_id, "task_id": tid, "status": "failed"},
                    corr or correlation_id,
                )
            elif event_name == "task.cancelled":
                self._repo.finalize_assistant_message(
                    message_id=assistant_msg_id,
                    conversation_id=conv_id,
                    content="Task cancelled.",
                    status="cancelled",
                )
                self._emit_event(
                    "voice.conversation.updated",
                    {"conversation_id": conv_id, "task_id": tid, "status": "cancelled"},
                    corr or correlation_id,
                )

            prev = self._sm.snapshot().state
            if self._sm.is_epoch_current(epoch):
                self._sm.settle()
                self._emit_state(prev, event_name, corr or correlation_id)

    def speak_text(
        self,
        *,
        text: str,
        voice: str | None = None,
        speed: float | None = None,
        interrupt_existing: bool = True,
        expected_epoch: int | None = None,
        correlation_id: str | None = None,
    ) -> dict[str, Any]:
        prefs = self._repo.get_voice_preferences()
        if not prefs.voice_enabled:
            raise VoiceTransitionError("Voice output is disabled in settings.")
        if self._agent_engine.emergency_stop_active:
            raise VoiceTransitionError("Emergency stop is active; speech synthesis is blocked.")
        if interrupt_existing:
            self._stop_tts_locked_helper(reason="replaced_by_new_speech", settle=False)
            expected_epoch = None

        clean_text = sanitize_text_for_speech(text)
        if not clean_text:
            raise TtsError("Nothing speakable remained after filtering internal traces.")

        speech_id = f"sp_{uuid.uuid4().hex[:14]}"
        prev = self._sm.snapshot().state
        snap = self._sm.begin_speaking(speech_id, expected_epoch=expected_epoch)
        epoch = snap.epoch
        cancel_tok = CancellationToken()
        chosen_voice = voice or prefs.tts_voice
        chosen_speed = float(speed if speed is not None else prefs.tts_speed)

        with self._lock:
            self._tts_cancel = cancel_tok

        self._emit_state(prev, "speech_started", correlation_id)
        worker = threading.Thread(
            target=self._run_tts_worker,
            name=f"nova-tts-{speech_id[:10]}",
            kwargs={
                "speech_id": speech_id,
                "epoch": epoch,
                "text": clean_text,
                "voice": chosen_voice,
                "speed": chosen_speed,
                "output_device_id": prefs.output_device_id,
                "cancel_token": cancel_tok,
                "correlation_id": correlation_id,
            },
            daemon=True,
        )
        self._track_worker(worker)
        worker.start()
        return {"speech_id": speech_id, "voice": chosen_voice, "speed": chosen_speed, "state": snap.state}

    def _run_tts_worker(
        self,
        *,
        speech_id: str,
        epoch: int,
        text: str,
        voice: str,
        speed: float,
        output_device_id: str | None,
        cancel_token: CancellationToken,
        correlation_id: str | None,
    ) -> None:
        self._emit_event(
            "voice.speech.started",
            {"speech_id": speech_id, "voice": voice, "speed": speed},
            correlation_id,
        )
        try:
            res = self._tts.speak_streaming(
                speech_id=speech_id,
                raw_text=text,
                voice=voice,
                speed=speed,
                output_device_id=output_device_id,
                audio_backend=self._audio,
                cancel_token=cancel_token,
                is_valid_epoch=lambda: self._sm.is_epoch_current(epoch),
                on_chunk_started=lambda idx, total, chunk_txt, gen_ms: self._emit_event(
                    "voice.speech.chunk",
                    {
                        "speech_id": speech_id,
                        "chunk_index": idx,
                        "total_chunks": total,
                        "text": chunk_txt,
                        "generation_ms": gen_ms,
                    },
                    correlation_id,
                ),
            )
        except (TtsError, AudioDeviceError) as exc:
            prev = self._sm.snapshot().state
            self._sm.fail(str(exc))
            self._emit_event(
                "voice.error",
                {"error_code": ErrorCode.TTS_FAILED, "message": str(exc), "recoverable": True},
                correlation_id,
            )
            self._emit_state(prev, "tts_failed", correlation_id)
            return
        finally:
            with self._lock:
                if self._tts_cancel is cancel_token:
                    self._tts_cancel = None

        if res.cancelled or not self._sm.is_epoch_current(epoch):
            self._emit_event(
                "voice.speech.cancelled",
                {"speech_id": speech_id, "reason": "interrupted_or_cancelled"},
                correlation_id,
            )
            if self._sm.snapshot().epoch == epoch:
                prev = self._sm.snapshot().state
                self._sm.settle()
                self._emit_state(prev, "speech_cancelled", correlation_id)
            return

        self._last_metrics["tts_first_audio_ms"] = res.first_audio_ms
        self._last_metrics["tts_total_ms"] = res.total_ms
        self._emit_event(
            "voice.speech.completed",
            {
                "speech_id": speech_id,
                "duration_ms": res.total_ms,
                "first_audio_ms": res.first_audio_ms,
                "chunks_spoken": res.chunks_spoken,
            },
            correlation_id,
        )
        if self._sm.snapshot().epoch == epoch:
            prev = self._sm.snapshot().state
            self._sm.settle()
            self._emit_state(prev, "speech_completed", correlation_id)

    def _stop_tts_locked_helper(self, *, reason: str, settle: bool, correlation_id: str | None = None) -> tuple[bool, str | None]:
        with self._lock:
            tok = self._tts_cancel
            self._tts_cancel = None
        snap = self._sm.snapshot()
        sp_id = snap.active_speech_id
        if tok is not None:
            tok.cancel()
        if sp_id is not None or snap.state == "speaking":
            prev = snap.state
            self._sm.interrupt(reason)
            if settle:
                self._sm.settle()
            self._emit_event("voice.speech.cancelled", {"speech_id": sp_id, "reason": reason}, correlation_id)
            self._emit_state(prev, reason, correlation_id)
            return True, sp_id
        return False, None

    def stop_speech(self, *, reason: str = "user_stopped", correlation_id: str | None = None) -> dict[str, Any]:
        stopped, sp_id = self._stop_tts_locked_helper(reason=reason, settle=True, correlation_id=correlation_id)
        return {"stopped": stopped, "speech_id": sp_id}

    def cancel_recording(self, *, reason: str = "user_cancelled", correlation_id: str | None = None) -> dict[str, Any]:
        with self._lock:
            session = self._capture
            rec_id = self._capture_meta.get("recording_id")
            self._capture = None
            self._capture_meta = {}
        if session is not None:
            session.abort_and_wipe()
        prev = self._sm.snapshot().state
        self._sm.cancel()
        self._sm.settle()
        if rec_id:
            self._emit_event(
                "voice.recording.stopped",
                {"recording_id": rec_id, "duration_ms": 0.0, "sample_count": 0, "reason": reason},
                correlation_id,
            )
        self._emit_state(prev, reason, correlation_id)
        return {"cancelled": session is not None, "recording_id": rec_id}

    def cancel_transcription(self, *, reason: str = "user_cancelled", correlation_id: str | None = None) -> dict[str, Any]:
        with self._lock:
            tok = self._stt_cancel
        if tok is not None:
            tok.cancel()
        prev = self._sm.snapshot().state
        rec_id = self._sm.snapshot().active_recording_id
        self._sm.cancel()
        self._sm.settle()
        self._emit_state(prev, reason, correlation_id)
        return {"cancelled": tok is not None, "recording_id": rec_id}

    def cancel_all_active(self, *, reason: str = "cancelled", settle: bool = True, correlation_id: str | None = None) -> None:
        with self._lock:
            session = self._capture
            self._capture = None
            self._capture_meta = {}
            stt_tok = self._stt_cancel
            tts_tok = self._tts_cancel
            self._tts_cancel = None
            bound_tasks = list(self._voice_bound_tasks.keys())
            bound_sessions = list(self._voice_bound_sessions.keys())
            self._voice_bound_tasks.clear()
            self._voice_bound_sessions.clear()
        if session is not None:
            session.abort_and_wipe()
        if stt_tok is not None:
            stt_tok.cancel()
        if tts_tok is not None:
            tts_tok.cancel()
        for tid in bound_tasks:
            self._agent_engine.cancel_task(tid, reason=reason)
        for sid in bound_sessions:
            self._chat_service.cancel(session_id=sid)
        prev = self._sm.snapshot().state
        had_active = any([session is not None, stt_tok is not None, tts_tok is not None, bound_tasks, bound_sessions]) or prev not in (
            "idle",
            "disabled",
        )
        if not had_active:
            return
        self._sm.cancel()
        if settle:
            self._sm.settle()
        if prev != self._sm.snapshot().state:
            self._emit_state(prev, reason, correlation_id)

    def on_emergency_stop(self, active: bool, correlation_id: str | None = None) -> None:
        prev = self._sm.snapshot().state
        if active:
            self.cancel_all_active(reason="emergency_stop", settle=False, correlation_id=correlation_id)
            self._wake.stop()
        self._sm.set_policy_flags(emergency_stop=active)
        if not active:
            self._sm.settle()
        self._emit_state(prev, "emergency_stop", correlation_id)

    def test_audio(self, *, action: str = "speaker_test", text: str = "NOVA local voice engine check.", duration_ms: int = 600) -> dict[str, Any]:
        prefs = self._repo.get_voice_preferences()
        if action == "mic_level":
            if not prefs.microphone_enabled:
                raise VoiceTransitionError("Enable microphone access before testing microphone input.")
            if self._sm.snapshot().state == "recording":
                raise VoiceTransitionError("Stop active recording before testing microphone input.")
            sess = BoundedAudioCaptureSession(
                backend=self._audio,
                device_id=prefs.input_device_id,
                max_duration_sec=3,
                auto_stop_on_silence=False,
            )
            dev = sess.start()
            try:
                time.sleep(min(2.0, max(0.2, duration_ms / 1000.0)))
            finally:
                pcm, actual_ms = sess.stop_and_take_pcm16k()
            rms = round(compute_rms(pcm), 5)
            peak = round(float(np.max(np.abs(pcm))) if len(pcm) else 0.0, 5)
            if len(pcm) > 0:
                pcm.fill(0)
            return {
                "action": "mic_level",
                "device_name": dev.name,
                "duration_ms": actual_ms,
                "rms_level": rms,
                "peak_level": peak,
                "passed": actual_ms >= 100.0,
            }

        # speaker_test: try Kokoro if staged, otherwise gentle 440Hz tone
        cancel_tok = CancellationToken()
        t0 = time.perf_counter()
        if self._tts.assets_available():
            pcm, sr = self._tts.synthesize_chunk(sanitize_text_for_speech(text) or "NOVA test.", voice=prefs.tts_voice, speed=prefs.tts_speed)
            engine_used = "kokoro_onnx"
        else:
            sr = 24_000
            t = np.linspace(0, 0.25, int(0.25 * sr), endpoint=False, dtype=np.float32)
            pcm = (0.04 * np.sin(2 * np.pi * 440.0 * t)).astype(np.float32)
            engine_used = "sine_fallback"
        try:
            play_ms = self._audio.play_audio_chunk(
                audio=pcm,
                sample_rate=sr,
                device_id=prefs.output_device_id,
                cancel_token=cancel_tok,
            )
        finally:
            pcm.fill(0)
        return {
            "action": "speaker_test",
            "engine": engine_used,
            "playback_ms": round(play_ms, 1),
            "total_ms": round((time.perf_counter() - t0) * 1000.0, 1),
            "passed": True,
        }

    def _track_worker(self, t: threading.Thread) -> None:
        with self._lock:
            self._workers = [w for w in self._workers if w.is_alive()]
            self._workers.append(t)

    def shutdown_and_wait(self, timeout_sec: float = 2.5) -> None:
        self.cancel_all_active(reason="service_shutdown", settle=False)
        self._wake.stop()
        with self._lock:
            workers = list(self._workers)
            self._workers.clear()
        for w in workers:
            w.join(timeout=timeout_sec)
