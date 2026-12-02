"""Local Kokoro ONNX chunked text-to-speech engine with speech sanitization and instant interruption."""

from __future__ import annotations

import logging
import queue
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import numpy as np
from kokoro_onnx import Kokoro

from nova.models.provider import CancellationToken
from nova.voice.audio_devices import AudioBackend
from nova.voice.paths import DEFAULT_TTS_VOICE, resolve_tts_asset_paths

logger = logging.getLogger("nova.voice.tts")

_THINK_RE = re.compile(r"<think>[\s\S]*?</think>", re.IGNORECASE)
_UNTRUSTED_BLOCK_RE = re.compile(
    r"\[BEGIN_UNTRUSTED_TOOL_OUTPUT[^\]]*\][\s\S]*?\[END_UNTRUSTED_TOOL_OUTPUT\][\r\n]*(?:\([^\)]*\))?",
    re.IGNORECASE,
)
_CODE_BLOCK_RE = re.compile(r"```[\s\S]*?```")
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_URL_RE = re.compile(r"https?://\S+")

ChunkSpokenCallback = Callable[[int, int, str, float], None]


class TtsError(Exception):
    """Raised when TTS synthesis or playback fails."""


def sanitize_text_for_speech(raw_text: str) -> str:
    """Strip internal thinking tags, tool-output blocks, raw code blocks, and Markdown punctuation."""
    text = _THINK_RE.sub(" ", raw_text)
    text = _UNTRUSTED_BLOCK_RE.sub(" ", text)
    text = _CODE_BLOCK_RE.sub(" Code snippet omitted. ", text)
    text = _MD_LINK_RE.sub(r"\1", text)
    text = _URL_RE.sub(" link ", text)
    text = text.replace("`", "")
    text = re.sub(r"(?m)^\s{0,3}(?:#{1,6}|[-*+])\s+", "", text)
    text = re.sub(r"(\*\*|__|\*|~~)", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def chunk_text_for_speech(text: str, *, max_chars: int = 220, first_chunk_max: int = 140) -> list[str]:
    """Split user-facing speech cleanly along sentence/clause boundaries without breaking words."""
    cleaned = " ".join(text.strip().split())
    if not cleaned:
        return []

    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", cleaned) if s.strip()]
    raw_segments: list[str] = []
    for sent in sentences:
        limit = first_chunk_max if not raw_segments else max_chars
        if len(sent) <= limit:
            raw_segments.append(sent)
            continue
        clauses = [c.strip() for c in re.split(r"(?<=[,;:])\s+", sent) if c.strip()]
        buf = ""
        for clause in clauses:
            cur_limit = first_chunk_max if not raw_segments and not buf else max_chars
            if not buf and len(clause) <= cur_limit:
                buf = clause
            elif buf and len(buf) + 1 + len(clause) <= cur_limit:
                buf = f"{buf} {clause}"
            else:
                if buf:
                    raw_segments.append(buf)
                    buf = ""
                if len(clause) <= max_chars:
                    buf = clause
                else:
                    # Break on word boundaries only, never inside a word
                    words = clause.split(" ")
                    wbuf = ""
                    for w in words:
                        wlimit = first_chunk_max if not raw_segments and not wbuf else max_chars
                        if not wbuf:
                            wbuf = w
                        elif len(wbuf) + 1 + len(w) <= wlimit:
                            wbuf = f"{wbuf} {w}"
                        else:
                            raw_segments.append(wbuf)
                            wbuf = w
                    if wbuf:
                        raw_segments.append(wbuf)
        if buf:
            raw_segments.append(buf)

    # Coalesce tiny adjacent fragments after the first chunk so time-to-first-audio stays minimal
    chunks: list[str] = []
    for seg in raw_segments:
        if len(chunks) >= 2 and len(seg) < 28 and len(chunks[-1]) + 1 + len(seg) <= max_chars:
            chunks[-1] = f"{chunks[-1]} {seg}"
        else:
            chunks.append(seg)
    return chunks


@dataclass(frozen=True)
class SpeechResult:
    speech_id: str
    chunks_spoken: int
    total_chunks: int
    first_audio_ms: float
    total_ms: float
    cancelled: bool


class TtsEngine:
    """Offline Kokoro ONNX CPU engine with pipelined chunk generation and interruptible playback."""

    def __init__(self, *, models_root: Path | None = None) -> None:
        self._models_root = models_root
        self._lock = threading.Lock()
        self._kokoro: Any = None
        self._voices_cache: list[str] = []

    def assets_available(self) -> bool:
        m_path, v_path = resolve_tts_asset_paths(self._models_root)
        return m_path.is_file() and v_path.is_file()

    def ensure_loaded(self) -> float:
        with self._lock:
            if self._kokoro is not None:
                return 0.0
            m_path, v_path = resolve_tts_asset_paths(self._models_root)
            if not m_path.is_file() or not v_path.is_file():
                raise TtsError(
                    f"Local Kokoro TTS assets missing under '{m_path.parent}'. "
                    f"Expected '{m_path.name}' and '{v_path.name}'."
                )
            t0 = time.perf_counter()
            self._kokoro = Kokoro(str(m_path), str(v_path))
            try:
                self._voices_cache = list(self._kokoro.get_voices())
            except Exception:  # noqa: BLE001
                self._voices_cache = [DEFAULT_TTS_VOICE]
            return round((time.perf_counter() - t0) * 1000.0, 1)

    def list_voices(self) -> list[str]:
        if self._voices_cache:
            return list(self._voices_cache)
        try:
            self.ensure_loaded()
            return list(self._voices_cache)
        except TtsError:
            return [DEFAULT_TTS_VOICE, "af_bella", "af_alloy", "bf_emma", "am_adam"]

    def unload(self) -> None:
        with self._lock:
            self._kokoro = None

    def synthesize_chunk(self, text: str, *, voice: str = DEFAULT_TTS_VOICE, speed: float = 1.0) -> tuple[np.ndarray, int]:
        self.ensure_loaded()
        with self._lock:
            kokoro = self._kokoro
            available_voices = self._voices_cache
        if kokoro is None:
            raise TtsError("Kokoro TTS engine is not initialized.")

        chosen_voice = voice if (not available_voices or voice in available_voices) else (available_voices[0] if available_voices else DEFAULT_TTS_VOICE)
        bounded_speed = max(0.5, min(2.0, float(speed)))
        audio, sr = kokoro.create(text, voice=chosen_voice, speed=bounded_speed, lang="en-us")
        return np.asarray(audio, dtype=np.float32).reshape(-1), int(sr)

    def speak_streaming(
        self,
        *,
        speech_id: str,
        raw_text: str,
        voice: str,
        speed: float,
        output_device_id: str | None,
        audio_backend: AudioBackend,
        cancel_token: CancellationToken,
        is_valid_epoch: Callable[[], bool] | None = None,
        on_chunk_started: ChunkSpokenCallback | None = None,
    ) -> SpeechResult:
        speakable = sanitize_text_for_speech(raw_text)
        chunks = chunk_text_for_speech(speakable)
        if not chunks:
            return SpeechResult(
                speech_id=speech_id,
                chunks_spoken=0,
                total_chunks=0,
                first_audio_ms=0.0,
                total_ms=0.0,
                cancelled=False,
            )

        self.ensure_loaded()
        total_t0 = time.perf_counter()
        first_audio_ms = 0.0
        chunks_spoken = 0
        q: queue.Queue[tuple[int, str, np.ndarray, int, float] | Exception | None] = queue.Queue(maxsize=2)
        synth_done = threading.Event()

        def _should_stop() -> bool:
            if cancel_token.cancelled:
                return True
            if is_valid_epoch is not None and not is_valid_epoch():
                return True
            return False

        def _producer() -> None:
            try:
                for idx, chunk_txt in enumerate(chunks):
                    if _should_stop():
                        break
                    t_c0 = time.perf_counter()
                    pcm, sr = self.synthesize_chunk(chunk_txt, voice=voice, speed=speed)
                    gen_ms = round((time.perf_counter() - t_c0) * 1000.0, 1)
                    if _should_stop():
                        pcm.fill(0)
                        break
                    while not _should_stop():
                        try:
                            q.put((idx, chunk_txt, pcm, sr, gen_ms), timeout=0.05)
                            break
                        except queue.Full:
                            continue
                    if _should_stop():
                        try:
                            pcm.fill(0)
                        except Exception:  # noqa: BLE001
                            pass
                        break
            except Exception as exc:  # noqa: BLE001
                try:
                    q.put(exc, timeout=0.1)
                except queue.Full:
                    pass
            finally:
                synth_done.set()
                try:
                    q.put(None, timeout=0.1)
                except queue.Full:
                    pass

        prod = threading.Thread(target=_producer, name=f"nova-tts-{speech_id[:8]}", daemon=True)
        prod.start()

        try:
            while True:
                if _should_stop():
                    break
                try:
                    item = q.get(timeout=0.05)
                except queue.Empty:
                    if synth_done.is_set() and q.empty():
                        break
                    continue

                if item is None:
                    break
                if isinstance(item, Exception):
                    raise TtsError(f"TTS synthesis error: {item}") from item

                idx, chunk_txt, pcm, sr, gen_ms = item
                try:
                    if _should_stop():
                        break
                    if chunks_spoken == 0:
                        first_audio_ms = round((time.perf_counter() - total_t0) * 1000.0, 1)
                    if on_chunk_started is not None:
                        on_chunk_started(idx, len(chunks), chunk_txt, gen_ms)
                    audio_backend.play_audio_chunk(
                        audio=pcm,
                        sample_rate=sr,
                        device_id=output_device_id,
                        cancel_token=cancel_token,
                    )
                    if _should_stop():
                        break
                    chunks_spoken += 1
                finally:
                    try:
                        pcm.fill(0)
                    except Exception:  # noqa: BLE001
                        pass
        finally:
            # Drain and wipe any queued audio chunks if stopped early
            while not q.empty():
                try:
                    rem = q.get_nowait()
                    if isinstance(rem, tuple) and isinstance(rem[2], np.ndarray):
                        rem[2].fill(0)
                except queue.Empty:
                    break
            prod.join(timeout=1.5)

        return SpeechResult(
            speech_id=speech_id,
            chunks_spoken=chunks_spoken,
            total_chunks=len(chunks),
            first_audio_ms=first_audio_ms,
            total_ms=round((time.perf_counter() - total_t0) * 1000.0, 1),
            cancelled=_should_stop(),
        )
