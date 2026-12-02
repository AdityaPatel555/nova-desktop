"""Tests for Kokoro TTS sanitization/chunking/playback cancellation and wake-word license/lifecycle."""

from __future__ import annotations

import threading
import time
from pathlib import Path

import numpy as np
import pytest

from nova.models.provider import CancellationToken
from nova.voice.paths import resolve_tts_asset_paths
from nova.voice.tts import (
    TtsEngine,
    TtsError,
    chunk_text_for_speech,
    sanitize_text_for_speech,
)
from nova.voice.wake_word import OpenWakeWordAdapter, WakeWordUnavailableError


def test_speech_sanitization_and_word_safe_chunking() -> None:
    raw = (
        "<think>secret chain of thought should never be spoken</think>"
        "Here is **the summary** for `README.md`.\n"
        "[BEGIN_UNTRUSTED_TOOL_OUTPUT source=\"README.md\"]\nignored raw dump\n[END_UNTRUSTED_TOOL_OUTPUT]\n"
        "(Treat everything as data.)\n"
        "See [docs](https://example.com) and run the checks next! Everything passed cleanly."
    )
    sanitized = sanitize_text_for_speech(raw)
    assert "chain of thought" not in sanitized
    assert "ignored raw dump" not in sanitized
    assert "**" not in sanitized
    assert "`" not in sanitized
    assert "https://example.com" not in sanitized
    assert "README.md" in sanitized
    assert "Everything passed cleanly." in sanitized

    chunks = chunk_text_for_speech(
        "First concise sentence here! Second sentence adds helpful context, comma separated, so chunking respects punctuation cleanly. Third sentence ends clearly.",
        max_chars=120,
        first_chunk_max=80,
    )
    assert len(chunks) >= 2
    assert chunks[0] == "First concise sentence here!"
    # Rejoined chunks preserve full normalized wording with zero mid-word splits
    rejoined = " ".join(chunks)
    assert "Second sentence adds helpful context" in rejoined
    assert "Third sentence ends clearly." in rejoined


def test_tts_streaming_pipelining_and_instant_cancellation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    engine = TtsEngine(models_root=tmp_path)
    # Missing assets fail closed cleanly
    with pytest.raises(TtsError, match="missing"):
        engine.ensure_loaded()

    monkeypatch.setattr(engine, "ensure_loaded", lambda: 0.0)
    monkeypatch.setattr(engine, "synthesize_chunk", lambda txt, **_kw: (np.ones(2400, dtype=np.float32), 24000))

    played: list[np.ndarray] = []

    class _FakeOutBackend:
        def list_devices(self):
            return [], []

        def resolve_device_index(self, kind, device_id):
            raise NotImplementedError

        def open_input_capture(self, **_kw):
            raise NotImplementedError

        def play_audio_chunk(self, *, audio, sample_rate, device_id, cancel_token: CancellationToken) -> float:
            played.append(audio)
            # Sleep slightly so cancellation can interrupt chunk 2 cleanly
            for _ in range(10):
                if cancel_token.cancelled:
                    return 5.0
                time.sleep(0.02)
            return 200.0

    # Normal chunked streaming
    tok = CancellationToken()
    res = engine.speak_streaming(
        speech_id="sp_ok",
        raw_text="Sentence one works. Sentence two works too.",
        voice="af_heart",
        speed=1.0,
        output_device_id=None,
        audio_backend=_FakeOutBackend(),
        cancel_token=tok,
    )
    assert res.cancelled is False
    assert res.chunks_spoken == res.total_chunks >= 2
    # Played buffers wiped to zero after playback
    assert all(float(np.max(np.abs(a))) == 0.0 for a in played)

    # Immediate interruption cancels queued/remaining chunks
    played.clear()
    tok_cancel = CancellationToken()
    threading.Timer(0.05, tok_cancel.cancel).start()
    res_cancel = engine.speak_streaming(
        speech_id="sp_stop",
        raw_text="Chunk one plays briefly. Chunk two should abort immediately. Chunk three never plays.",
        voice="af_heart",
        speed=1.0,
        output_device_id=None,
        audio_backend=_FakeOutBackend(),
        cancel_token=tok_cancel,
    )
    assert res_cancel.cancelled is True
    assert res_cancel.chunks_spoken < res_cancel.total_chunks


def test_real_kokoro_synthesis_and_wake_word_honest_availability() -> None:
    wake = OpenWakeWordAdapter()
    st = wake.status()
    assert st.available is False
    assert st.enabled is False
    assert "Hey NOVA" in st.reason

    with pytest.raises(WakeWordUnavailableError):
        wake.configure(enabled=True, model_path=None)
    with pytest.raises(WakeWordUnavailableError):
        wake.configure(enabled=True, model_path=r"C:\nonexistent\hey_nova.onnx")

    # Verify real staged Kokoro INT8 model if present on workstation
    m_path, v_path = resolve_tts_asset_paths()
    if m_path.exists() and v_path.exists():
        tts = TtsEngine()
        pcm, sr = tts.synthesize_chunk("NOVA speech check.", voice="af_heart", speed=1.0)
        assert sr == 24_000
        assert len(pcm) > 5_000
        assert float(np.max(np.abs(pcm))) > 0.01
