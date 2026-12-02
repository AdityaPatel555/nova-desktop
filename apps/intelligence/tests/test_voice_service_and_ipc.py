"""End-to-end Python IPC and VoiceService lifecycle, STT->M3 Agent->TTS bridge, cancellation, and error recovery tests."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

import numpy as np

from nova.ipc.dispatcher import IpcDispatcher
from nova.ipc.protocol import (
    AudioDeviceInfo,
    ErrorEnvelope,
    EventEnvelope,
    ModelInspection,
    OllamaStatus,
    RequestEnvelope,
    ResponseEnvelope,
)
from nova.models.provider import CancellationToken, ChatRequest, StreamChunk
from nova.storage.agent_ledger import AgentLedgerRepository
from nova.storage.database import EncryptedDatabase
from nova.storage.repository import NovaRepository
from nova.voice.service import VoiceService
from nova.voice.stt import TranscriptionResult


class _FakeVoiceProvider:
    def health_check(self, host: str | None = None, target_model: str | None = None) -> OllamaStatus:
        return OllamaStatus(
            reachable=True,
            base_url=host or "http://localhost:11434",
            target_model=target_model or "qwen3.5:9b",
            target_model_installed=True,
            installed_models=["qwen3.5:9b"],
        )

    def inspect_model(self, host: str, model: str) -> ModelInspection | None:
        return None

    def stream_chat(self, request: ChatRequest, cancel_token: CancellationToken):
        if cancel_token.cancelled:
            return
        if request.format_schema is not None:
            yield StreamChunk(
                delta=json.dumps({"steps": ["List workspace files", "Summarize"], "rationale": "Voice command"}),
                phase="responding",
                done=True,
            )
            return
        tool_msgs = [m for m in request.messages if m.role == "tool"]
        if not tool_msgs:
            yield StreamChunk(
                delta="",
                phase="responding",
                done=True,
                tool_calls=[{"id": "c1", "function": {"name": "workspace_list_files", "arguments": {"subpath": "."}}}],
            )
            return
        yield StreamChunk(
            delta="<think>hidden thought</think>Your workspace contains README.md. Everything is ready!",
            phase="responding",
            done=True,
        )


class _StubCaptureHandle:
    def __init__(self) -> None:
        self.stopped = False
        self.closed = False

    def stop(self) -> None:
        self.stopped = True

    def close(self) -> None:
        self.closed = True


class _StubAudioBackend:
    def __init__(self) -> None:
        self.handle = _StubCaptureHandle()
        self.played_chunks: list[np.ndarray] = []
        self.callback = None
        self.play_delay_sec = 0.01

    def list_devices(self):
        return (
            [AudioDeviceInfo(id="stub:in:0", name="Stub Mic", kind="input", host_api="StubAPI", max_channels=1, default_sample_rate=16000, is_default=True)],
            [AudioDeviceInfo(id="stub:out:0", name="Stub Speaker", kind="output", host_api="StubAPI", max_channels=2, default_sample_rate=24000, is_default=True)],
        )

    def resolve_device_index(self, kind: str, device_id: str | None):
        ins, outs = self.list_devices()
        pool = ins if kind == "input" else outs
        return 0, pool[0]

    def open_input_capture(self, *, device_id, sample_rate, callback):
        self.callback = callback
        return self.handle, 16000, self.list_devices()[0][0]

    def play_audio_chunk(self, *, audio, sample_rate, device_id, cancel_token: CancellationToken) -> float:
        self.played_chunks.append(np.array(audio, copy=True))
        steps = max(1, int(self.play_delay_sec / 0.01))
        for _ in range(steps):
            if cancel_token.cancelled:
                return 1.0
            time.sleep(0.01)
        return self.play_delay_sec * 1000.0


class _StubStt:
    def __init__(self, text: str = "List workspace files", slow_sec: float = 0.0) -> None:
        self.text = text
        self.slow_sec = slow_sec

    def transcribe(self, audio_pcm_16k, *, model_name="small.en", language="en", cancel_token=None, on_partial=None):
        if on_partial is not None:
            on_partial(self.text[:8], 5.0)
        if self.slow_sec > 0 and cancel_token is not None:
            deadline = time.monotonic() + self.slow_sec
            while time.monotonic() < deadline:
                if cancel_token.cancelled:
                    from nova.voice.stt import SttError

                    raise SttError("Transcription cancelled")
                time.sleep(0.01)
        try:
            audio_pcm_16k.fill(0)
        except Exception:  # noqa: BLE001
            pass
        return TranscriptionResult(
            text=self.text,
            language=language,
            duration_ms=12.0,
            audio_duration_ms=400.0,
            model=model_name,
        )


class _StubTts:
    def assets_available(self) -> bool:
        return True

    def ensure_loaded(self) -> float:
        return 1.0

    def list_voices(self) -> list[str]:
        return ["af_heart", "af_bella"]

    def synthesize_chunk(self, text: str, *, voice: str = "af_heart", speed: float = 1.0):
        return np.ones(1200, dtype=np.float32) * 0.1, 24000

    def speak_streaming(
        self,
        *,
        speech_id,
        raw_text,
        voice,
        speed,
        output_device_id,
        audio_backend,
        cancel_token,
        is_valid_epoch=None,
        on_chunk_started=None,
    ):
        from nova.voice.tts import TtsEngine, sanitize_text_for_speech

        eng = TtsEngine()
        eng.ensure_loaded = lambda: 0.0  # type: ignore[method-assign]
        eng.synthesize_chunk = self.synthesize_chunk  # type: ignore[method-assign]
        return eng.speak_streaming(
            speech_id=speech_id,
            raw_text=sanitize_text_for_speech(raw_text),
            voice=voice,
            speed=speed,
            output_device_id=output_device_id,
            audio_backend=audio_backend,
            cancel_token=cancel_token,
            is_valid_epoch=is_valid_epoch,
            on_chunk_started=on_chunk_started,
        )


def _setup(tmp_path: Path, *, stt_slow_sec: float = 0.0, play_delay_sec: float = 0.01):
    db = EncryptedDatabase(db_path=tmp_path / "nova.db", key_hex_override="abcd1234" * 8)
    db.open()
    repo = NovaRepository(db)
    ledger = AgentLedgerRepository(db)
    events: list[EventEnvelope] = []
    audio = _StubAudioBackend()
    audio.play_delay_sec = play_delay_sec

    disp = IpcDispatcher(
        emit_event=events.append,
        repo=repo,
        ledger=ledger,
        provider=_FakeVoiceProvider(),
        use_host_broker=False,
    )
    vs = VoiceService(
        repo=repo,
        emit_event=disp._emit_chat_event,
        chat_service=disp._chat_service,  # type: ignore[arg-type]
        agent_engine=disp._agent_engine,  # type: ignore[arg-type]
        audio_backend=audio,
        stt=_StubStt(slow_sec=stt_slow_sec),  # type: ignore[arg-type]
        tts=_StubTts(),  # type: ignore[arg-type]
    )
    disp._voice_service = vs
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "README.md").write_text("# NOVA", encoding="utf-8")
    disp.dispatch(RequestEnvelope(protocol_version="1.1", id="r_root", method="workspace.sync_roots", params={"roots": [str(ws)]}))
    return db, disp, events, audio


def test_voice_pipeline_microphone_to_agent_history_and_tts(tmp_path: Path) -> None:
    db, disp, events, audio = _setup(tmp_path)

    # Blocked while mic disabled by default
    blocked = disp.dispatch(RequestEnvelope(protocol_version="1.1", id="r_blk", method="voice.recording.start", params={}))
    assert isinstance(blocked, ErrorEnvelope)
    assert blocked.error.code == "MICROPHONE_DISABLED"

    # Configure microphone + verify devices
    devs = disp.dispatch(RequestEnvelope(protocol_version="1.1", id="r_dev", method="voice.devices.list", params={}))
    assert isinstance(devs, ResponseEnvelope) and len(devs.result["inputs"]) == 1
    cfg = disp.dispatch(RequestEnvelope(protocol_version="1.1", id="r_cfg", method="voice.input.configure", params={"microphone_enabled": True}))
    assert isinstance(cfg, ResponseEnvelope) and cfg.result["preferences"]["microphone_enabled"] is True

    # Start push-to-talk capture, feed speech audio, then stop
    started = disp.dispatch(RequestEnvelope(protocol_version="1.1", id="r_start", method="voice.recording.start", params={"mode": "push_to_talk", "route": "agent"}))
    assert isinstance(started, ResponseEnvelope)
    assert audio.callback is not None
    audio.callback(np.full(3200, 0.2, dtype=np.float32))

    # Concurrent recording blocked
    dup = disp.dispatch(RequestEnvelope(protocol_version="1.1", id="r_dup", method="voice.recording.start", params={}))
    assert isinstance(dup, ErrorEnvelope) and dup.error.code == "RECORDING_ACTIVE"

    stopped = disp.dispatch(RequestEnvelope(protocol_version="1.1", id="r_stop", method="voice.recording.stop", params={}))
    assert isinstance(stopped, ResponseEnvelope) and stopped.result["transcribing"] is True

    # Wait for transcription -> M3 agent -> conversation preservation -> Kokoro TTS speech completion
    deadline = time.monotonic() + 8.0
    speech_done = None
    while time.monotonic() < deadline:
        speech_done = next((e for e in events if e.event == "voice.speech.completed"), None)
        if speech_done is not None:
            break
        time.sleep(0.02)

    assert speech_done is not None
    assert any(e.event == "voice.transcription.completed" and e.payload["text"] == "List workspace files" for e in events)
    assert any(e.event == "task.completed" for e in events)
    assert len(audio.played_chunks) >= 1
    assert all(e.event != "voice.speech.chunk" or "hidden thought" not in e.payload.get("text", "") for e in events)

    # Response preserved in normal conversation history
    convs = disp.dispatch(RequestEnvelope(protocol_version="1.1", id="r_convs", method="conversation.list", params={}))
    assert isinstance(convs, ResponseEnvelope) and len(convs.result["conversations"]) == 1
    conv_id = convs.result["conversations"][0]["id"]
    conv_det = disp.dispatch(RequestEnvelope(protocol_version="1.1", id="r_det", method="conversation.get", params={"conversation_id": conv_id}))
    assert isinstance(conv_det, ResponseEnvelope)
    msgs = conv_det.result["messages"]
    assert msgs[0]["role"] == "user" and msgs[0]["content"] == "List workspace files"
    assert msgs[1]["role"] == "assistant" and msgs[1]["status"] == "completed"
    assert "README.md" in msgs[1]["content"]

    disp.shutdown_services()
    db.close()


def test_voice_cancel_interrupt_emergency_stop_and_audio_test(tmp_path: Path) -> None:
    db, disp, events, audio = _setup(tmp_path, stt_slow_sec=1.5, play_delay_sec=0.4)
    disp.dispatch(RequestEnvelope(protocol_version="1.1", id="r_cfg", method="voice.input.configure", params={"microphone_enabled": True}))

    # 1. Cancel active recording cleanly without transcribing
    disp.dispatch(RequestEnvelope(protocol_version="1.1", id="r_s1", method="voice.recording.start", params={}))
    assert audio.callback is not None
    audio.callback(np.full(1600, 0.2, dtype=np.float32))
    cancel_rec = disp.dispatch(RequestEnvelope(protocol_version="1.1", id="r_c1", method="voice.recording.cancel", params={}))
    assert isinstance(cancel_rec, ResponseEnvelope) and cancel_rec.result["cancelled"] is True
    assert audio.handle.closed is True

    # 2. Interrupt active speaker playback immediately
    spk = disp.dispatch(
        RequestEnvelope(
            protocol_version="1.1",
            id="r_spk",
            method="voice.speech.speak",
            params={"text": "First spoken chunk here. Second chunk should not play after stop."},
        )
    )
    assert isinstance(spk, ResponseEnvelope)
    time.sleep(0.05)
    stop_sp = disp.dispatch(RequestEnvelope(protocol_version="1.1", id="r_stp", method="voice.speech.stop", params={}))
    assert isinstance(stop_sp, ResponseEnvelope) and stop_sp.result["stopped"] is True
    assert any(e.event == "voice.speech.cancelled" for e in events)

    # 3. Cancel mid-transcription
    disp.dispatch(RequestEnvelope(protocol_version="1.1", id="r_s2", method="voice.recording.start", params={}))
    audio.callback(np.full(3200, 0.2, dtype=np.float32))
    disp.dispatch(RequestEnvelope(protocol_version="1.1", id="r_e2", method="voice.recording.stop", params={}))
    time.sleep(0.05)
    c_tr = disp.dispatch(RequestEnvelope(protocol_version="1.1", id="r_ct", method="voice.transcription.cancel", params={}))
    assert isinstance(c_tr, ResponseEnvelope) and c_tr.result["cancelled"] is True

    # 4. Audio hardware test works for speaker_test
    t_spk = disp.dispatch(RequestEnvelope(protocol_version="1.1", id="r_t1", method="voice.audio.test", params={"action": "speaker_test"}))
    assert isinstance(t_spk, ResponseEnvelope) and t_spk.result["passed"] is True

    # 5. Emergency stop blocks voice recording and speech
    disp.dispatch(RequestEnvelope(protocol_version="1.1", id="r_es", method="agent.emergency_stop", params={"active": True}))
    blk_rec = disp.dispatch(RequestEnvelope(protocol_version="1.1", id="r_br", method="voice.recording.start", params={}))
    blk_spk = disp.dispatch(RequestEnvelope(protocol_version="1.1", id="r_bs", method="voice.speech.speak", params={"text": "Nope"}))
    assert isinstance(blk_rec, ErrorEnvelope) and blk_rec.error.code == "EMERGENCY_STOP_ACTIVE"
    assert isinstance(blk_spk, ErrorEnvelope) and blk_spk.error.code == "EMERGENCY_STOP_ACTIVE"

    disp.shutdown_services()
    db.close()
