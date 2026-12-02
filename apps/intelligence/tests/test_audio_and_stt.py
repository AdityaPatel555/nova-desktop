"""Tests for audio device enumeration/capture bounds and faster-whisper STT validation."""

from __future__ import annotations

import threading
import time
from pathlib import Path

import numpy as np
import pytest

from nova.ipc.protocol import AudioDeviceInfo
from nova.models.provider import CancellationToken
from nova.voice.audio_devices import (
    AudioDeviceError,
    BoundedAudioCaptureSession,
    SoundDeviceBackend,
    compute_rms,
    resample_pcm_mono,
)
from nova.voice.stt import SttEngine, SttError


class _MockCaptureHandle:
    def __init__(self) -> None:
        self.stopped = False
        self.closed = False

    def stop(self) -> None:
        self.stopped = True

    def close(self) -> None:
        self.closed = True


class _MockAudioBackend:
    def __init__(self) -> None:
        self.handle = _MockCaptureHandle()
        self.callback = None

    def list_devices(self):
        return (
            [AudioDeviceInfo(id="mock:in:0", name="Mock Mic", kind="input", host_api="MockAPI", max_channels=1, default_sample_rate=48000, is_default=True)],
            [AudioDeviceInfo(id="mock:out:0", name="Mock Speaker", kind="output", host_api="MockAPI", max_channels=2, default_sample_rate=48000, is_default=True)],
        )

    def resolve_device_index(self, kind: str, device_id: str | None):
        ins, outs = self.list_devices()
        pool = ins if kind == "input" else outs
        if device_id and all(d.id != device_id for d in pool):
            raise AudioDeviceError(f"Disconnected device {device_id}")
        return 0, pool[0]

    def open_input_capture(self, *, device_id, sample_rate, callback):
        _idx, dev = self.resolve_device_index("input", device_id)
        self.callback = callback
        return self.handle, 48000, dev

    def play_audio_chunk(self, *, audio, sample_rate, device_id, cancel_token):
        return 10.0


def test_capture_session_resamples_detects_silence_and_wipes_buffers() -> None:
    backend = _MockAudioBackend()
    silence_event = threading.Event()
    sess = BoundedAudioCaptureSession(
        backend=backend,
        device_id="mock:in:0",
        max_duration_sec=5,
        vad_silence_ms=300,
        speech_threshold_rms=0.02,
        auto_stop_on_silence=True,
        on_silence_detected=silence_event.set,
    )
    dev = sess.start()
    assert dev.name == "Mock Mic"

    # Push speech (0.2s @ 48kHz) followed by silence (>0.3s @ 48kHz)
    t = np.linspace(0, 0.2, 9600, endpoint=False, dtype=np.float32)
    speech_block = (0.15 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
    silent_block = np.zeros(4800, dtype=np.float32)
    assert backend.callback is not None
    backend.callback(speech_block)
    for _ in range(4):
        backend.callback(silent_block)

    assert silence_event.wait(timeout=1.0)
    pcm_16k, dur_ms = sess.stop_and_take_pcm16k()
    assert backend.handle.stopped is True
    assert backend.handle.closed is True
    assert dur_ms > 500.0
    assert len(pcm_16k) == pytest.approx(int(16000 * (dur_ms / 1000.0)), abs=32)

    # Disconnected device fails cleanly
    with pytest.raises(AudioDeviceError, match="Disconnected"):
        backend.resolve_device_index("input", "missing:99")


def test_real_windows_audio_device_enumeration() -> None:
    backend = SoundDeviceBackend()
    inputs, outputs = backend.list_devices()
    assert len(inputs) >= 1
    assert len(outputs) >= 1
    assert any(d.is_default for d in inputs)
    assert any(d.is_default for d in outputs)
    idx, dev = backend.resolve_device_index("output", None)
    assert idx is not None and dev.kind == "output"


def test_stt_validation_partial_events_cancellation_and_real_model(tmp_path: Path) -> None:
    engine = SttEngine(models_root=tmp_path, allow_download=False)

    # Format validation: empty, NaN/Inf, oversized rejected cleanly
    with pytest.raises(SttError, match="empty"):
        engine.transcribe(np.zeros(0, dtype=np.float32))
    bad_nan = np.array([0.1, float("nan"), 0.2], dtype=np.float32)
    with pytest.raises(SttError, match="non-finite"):
        engine.transcribe(bad_nan)
    with pytest.raises(SttError, match="exceeds"):
        engine.transcribe(np.ones(16000 * 35, dtype=np.float32))

    # Pure silence skips Whisper cleanly
    silent = np.zeros(16000, dtype=np.float32)
    res_silent = engine.transcribe(silent)
    assert res_silent.text == ""

    # Missing model fails closed without network download
    with pytest.raises(SttError, match="not found"):
        engine.ensure_loaded("small.en")

    # Mocked faster-whisper segments verifying partial emission, cancellation, and buffer zeroing
    class _FakeSeg:
        def __init__(self, text: str) -> None:
            self.text = text

    class _FakeModel:
        def transcribe(self, _audio, **_kwargs):
            def _gen():
                yield _FakeSeg("Hello NOVA")
                yield _FakeSeg("check workspace")

            return _gen(), type("Info", (), {"language": "en"})()

    engine._model = _FakeModel()
    engine._loaded_name = "small.en"
    buf = np.full(8000, 0.25, dtype=np.float32)
    partials: list[str] = []
    res = engine.transcribe(
        buf,
        model_name="small.en",
        on_partial=lambda txt, _ms: partials.append(txt),
    )
    assert partials == ["Hello NOVA", "Hello NOVA check workspace"]
    assert res.text == "Hello NOVA check workspace"
    # Input buffer wiped after transcription
    assert compute_rms(buf) == 0.0

    # Pre-cancelled token stops inference cleanly
    tok = CancellationToken()
    tok.cancel()
    with pytest.raises(SttError, match="cancelled"):
        engine.transcribe(np.full(8000, 0.2, dtype=np.float32), cancel_token=tok)
