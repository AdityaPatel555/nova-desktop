"""Windows audio device discovery, bounded capture sessions, and interruptible speaker playback."""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from typing import Callable, Protocol

import numpy as np
import sounddevice as sd

from nova.ipc.protocol import AudioDeviceInfo
from nova.models.provider import CancellationToken

logger = logging.getLogger("nova.voice.audio")

TARGET_CAPTURE_SAMPLE_RATE = 16_000
MAX_CAPTURE_SECONDS = 30
MAX_CAPTURE_SAMPLES = TARGET_CAPTURE_SAMPLE_RATE * MAX_CAPTURE_SECONDS
_HOST_API_PRIORITY = {
    "Windows WASAPI": 0,
    "MME": 1,
    "Windows DirectSound": 2,
}


class AudioDeviceError(Exception):
    """Raised when an audio input or output device is missing, disconnected, or inaccessible."""


def resample_pcm_mono(audio: np.ndarray, src_sr: int, dst_sr: int) -> np.ndarray:
    """Resample 1D float32 PCM cleanly using bounded linear interpolation."""
    arr = np.asarray(audio, dtype=np.float32).reshape(-1)
    if len(arr) == 0 or src_sr == dst_sr:
        return np.array(arr, dtype=np.float32, copy=True)
    if src_sr <= 0 or dst_sr <= 0:
        raise ValueError("Sample rates must be positive.")
    n_out = max(1, int(round(len(arr) * (dst_sr / src_sr))))
    x_old = np.linspace(0.0, 1.0, len(arr), endpoint=False)
    x_new = np.linspace(0.0, 1.0, n_out, endpoint=False)
    return np.interp(x_new, x_old, arr).astype(np.float32)


def compute_rms(audio: np.ndarray) -> float:
    if len(audio) == 0:
        return 0.0
    return float(np.sqrt(np.mean(np.square(audio, dtype=np.float64))))


class CaptureHandle(Protocol):
    def stop(self) -> None: ...
    def close(self) -> None: ...


class AudioBackend(Protocol):
    """Abstract audio I/O backend supporting live Windows PortAudio and deterministic test mocks."""

    def list_devices(self) -> tuple[list[AudioDeviceInfo], list[AudioDeviceInfo]]: ...

    def resolve_device_index(self, kind: str, device_id: str | None) -> tuple[int | None, AudioDeviceInfo]: ...

    def open_input_capture(
        self,
        *,
        device_id: str | None,
        sample_rate: int,
        callback: Callable[[np.ndarray], None],
    ) -> tuple[CaptureHandle, int, AudioDeviceInfo]: ...

    def play_audio_chunk(
        self,
        *,
        audio: np.ndarray,
        sample_rate: int,
        device_id: str | None,
        cancel_token: CancellationToken,
    ) -> float: ...


class SoundDeviceBackend:
    """Real Windows audio backend backed by PortAudio (`sounddevice`)."""

    def __init__(self) -> None:
        self._stream_lock = threading.Lock()

    def list_devices(self) -> tuple[list[AudioDeviceInfo], list[AudioDeviceInfo]]:
        try:
            hostapis = sd.query_hostapis()
            raw_devices = sd.query_devices()
            default_in_idx, default_out_idx = sd.default.device
        except Exception as exc:  # noqa: BLE001
            raise AudioDeviceError(f"Failed to enumerate audio devices: {exc}") from exc

        best_in: dict[str, tuple[int, AudioDeviceInfo]] = {}
        best_out: dict[str, tuple[int, AudioDeviceInfo]] = {}

        for idx, dev in enumerate(raw_devices):
            api_idx = int(dev.get("hostapi", -1))
            api_info = hostapis[api_idx] if 0 <= api_idx < len(hostapis) else {}
            api_name = str(api_info.get("name", "Unknown"))
            if api_name not in _HOST_API_PRIORITY:
                continue
            prio = _HOST_API_PRIORITY[api_name]
            name = " ".join(str(dev.get("name", f"Device {idx}")).split())
            sr = float(dev.get("default_samplerate") or 44100.0)

            in_ch = int(dev.get("max_input_channels") or 0)
            if in_ch > 0:
                is_def = idx == default_in_idx or idx == api_info.get("default_input_device")
                info = AudioDeviceInfo(
                    id=f"sd:in:{idx}",
                    name=name,
                    kind="input",
                    host_api=api_name,
                    max_channels=in_ch,
                    default_sample_rate=sr,
                    is_default=bool(idx == default_in_idx),
                )
                key = name.lower()
                cur = best_in.get(key)
                if cur is None or (prio, 0 if is_def else 1) < (cur[0], 0 if cur[1].is_default else 1):
                    best_in[key] = (prio, info)

            out_ch = int(dev.get("max_output_channels") or 0)
            if out_ch > 0:
                is_def = idx == default_out_idx or idx == api_info.get("default_output_device")
                info = AudioDeviceInfo(
                    id=f"sd:out:{idx}",
                    name=name,
                    kind="output",
                    host_api=api_name,
                    max_channels=out_ch,
                    default_sample_rate=sr,
                    is_default=bool(idx == default_out_idx),
                )
                key = name.lower()
                cur = best_out.get(key)
                if cur is None or (prio, 0 if is_def else 1) < (cur[0], 0 if cur[1].is_default else 1):
                    best_out[key] = (prio, info)

        inputs = sorted((v[1] for v in best_in.values()), key=lambda d: (not d.is_default, d.name.lower()))
        outputs = sorted((v[1] for v in best_out.values()), key=lambda d: (not d.is_default, d.name.lower()))
        if inputs and not any(d.is_default for d in inputs):
            inputs[0] = inputs[0].model_copy(update={"is_default": True})
        if outputs and not any(d.is_default for d in outputs):
            outputs[0] = outputs[0].model_copy(update={"is_default": True})
        return inputs, outputs

    def resolve_device_index(self, kind: str, device_id: str | None) -> tuple[int | None, AudioDeviceInfo]:
        inputs, outputs = self.list_devices()
        pool = inputs if kind == "input" else outputs
        if not pool:
            raise AudioDeviceError(f"No {kind} audio devices are available on this system.")

        selected: AudioDeviceInfo | None = None
        if device_id and device_id.strip():
            selected = next((d for d in pool if d.id == device_id), None)
            if selected is None:
                raise AudioDeviceError(f"Selected {kind} audio device '{device_id}' is unavailable or disconnected.")
        else:
            selected = next((d for d in pool if d.is_default), pool[0])

        try:
            raw_idx = int(selected.id.rsplit(":", 1)[1])
        except (IndexError, ValueError) as exc:
            raise AudioDeviceError(f"Invalid audio device identifier '{selected.id}'.") from exc
        return raw_idx, selected

    def open_input_capture(
        self,
        *,
        device_id: str | None,
        sample_rate: int,
        callback: Callable[[np.ndarray], None],
    ) -> tuple[CaptureHandle, int, AudioDeviceInfo]:
        dev_idx, dev_info = self.resolve_device_index("input", device_id)
        try:
            sd.check_input_settings(device=dev_idx, samplerate=sample_rate, channels=1, dtype="float32")
            actual_sr = sample_rate
        except Exception:  # noqa: BLE001
            actual_sr = int(dev_info.default_sample_rate or 44100)

        def _sd_cb(indata: np.ndarray, _frames: int, _time: object, status: object) -> None:
            if status:
                logger.debug("Input stream status: %s", status)
            mono = np.array(indata[:, 0] if indata.ndim > 1 else indata, dtype=np.float32, copy=True)
            callback(mono)

        try:
            stream = sd.InputStream(
                device=dev_idx,
                samplerate=actual_sr,
                channels=1,
                dtype="float32",
                blocksize=max(256, int(actual_sr * 0.04)),
                callback=_sd_cb,
            )
            stream.start()
        except Exception as exc:  # noqa: BLE001
            raise AudioDeviceError(
                f"Failed to open microphone '{dev_info.name}': {exc}"
            ) from exc
        return stream, actual_sr, dev_info

    def play_audio_chunk(
        self,
        *,
        audio: np.ndarray,
        sample_rate: int,
        device_id: str | None,
        cancel_token: CancellationToken,
    ) -> float:
        if len(audio) == 0:
            return 0.0
        dev_idx, dev_info = self.resolve_device_index("output", device_id)
        target_sr = int(dev_info.default_sample_rate or sample_rate)
        try:
            sd.check_output_settings(device=dev_idx, samplerate=sample_rate, channels=1, dtype="float32")
            play_sr = sample_rate
            pcm = np.asarray(audio, dtype=np.float32).reshape(-1)
        except Exception:  # noqa: BLE001
            play_sr = target_sr
            pcm = resample_pcm_mono(audio, sample_rate, play_sr)

        pcm = np.clip(pcm, -1.0, 1.0).astype(np.float32)
        pos = 0
        total = len(pcm)
        finished = threading.Event()
        err_box: list[str] = []

        def _out_cb(outdata: np.ndarray, frames: int, _time: object, status: object) -> None:
            nonlocal pos
            if status:
                logger.debug("Output stream status: %s", status)
            if cancel_token.cancelled:
                outdata.fill(0)
                finished.set()
                raise sd.CallbackAbort
            remain = total - pos
            if remain <= 0:
                outdata.fill(0)
                finished.set()
                raise sd.CallbackStop
            take = min(frames, remain)
            outdata[:take, 0] = pcm[pos : pos + take]
            if take < frames:
                outdata[take:, 0] = 0.0
            pos += take

        t0 = time.perf_counter()
        stream: sd.OutputStream | None = None
        try:
            with self._stream_lock:
                if cancel_token.cancelled:
                    return 0.0
                stream = sd.OutputStream(
                    device=dev_idx,
                    samplerate=play_sr,
                    channels=1,
                    dtype="float32",
                    blocksize=max(256, int(play_sr * 0.04)),
                    callback=_out_cb,
                    finished_callback=finished.set,
                )
                stream.start()
            while not finished.wait(timeout=0.03):
                if cancel_token.cancelled:
                    try:
                        stream.abort(ignore_errors=True)
                    except Exception:  # noqa: BLE001
                        pass
                    break
        except Exception as exc:  # noqa: BLE001
            err_box.append(str(exc))
            raise AudioDeviceError(f"Speaker playback failed on '{dev_info.name}': {exc}") from exc
        finally:
            if stream is not None:
                try:
                    stream.stop(ignore_errors=True)
                except Exception:  # noqa: BLE001
                    pass
                try:
                    stream.close(ignore_errors=True)
                except Exception:  # noqa: BLE001
                    pass
            pcm.fill(0)

        return (time.perf_counter() - t0) * 1000.0


class BoundedAudioCaptureSession:
    """Single-owner bounded microphone buffer with optional VAD silence auto-stop."""

    def __init__(
        self,
        *,
        backend: AudioBackend,
        device_id: str | None,
        max_duration_sec: int = 25,
        vad_silence_ms: int = 900,
        speech_threshold_rms: float = 0.012,
        auto_stop_on_silence: bool = False,
        on_silence_detected: Callable[[], None] | None = None,
        on_max_duration: Callable[[], None] | None = None,
    ) -> None:
        self._backend = backend
        self._device_id = device_id
        self._max_duration_sec = max(3, min(MAX_CAPTURE_SECONDS, max_duration_sec))
        self._vad_silence_ms = max(300, min(4000, vad_silence_ms))
        self._speech_threshold = speech_threshold_rms
        self._auto_stop_on_silence = auto_stop_on_silence
        self._on_silence = on_silence_detected
        self._on_max_duration = on_max_duration

        self._lock = threading.Lock()
        self._chunks: list[np.ndarray] = []
        self._capture_sr = TARGET_CAPTURE_SAMPLE_RATE
        self._total_samples = 0
        self._max_samples = 0
        self._speech_seen = False
        self._silence_samples = 0
        self._stopped = False
        self._triggered_auto_stop = False
        self._handle: CaptureHandle | None = None
        self.device_info: AudioDeviceInfo | None = None
        self.started_at = 0.0

    def start(self) -> AudioDeviceInfo:
        handle, actual_sr, dev_info = self._backend.open_input_capture(
            device_id=self._device_id,
            sample_rate=TARGET_CAPTURE_SAMPLE_RATE,
            callback=self._on_audio_block,
        )
        with self._lock:
            self._handle = handle
            self._capture_sr = actual_sr
            self._max_samples = actual_sr * self._max_duration_sec
            self.device_info = dev_info
            self.started_at = time.perf_counter()
        return dev_info

    def _on_audio_block(self, mono: np.ndarray) -> None:
        fire_max = False
        fire_silence = False
        with self._lock:
            if self._stopped or len(mono) == 0:
                return
            remaining = self._max_samples - self._total_samples
            if remaining <= 0:
                if not self._triggered_auto_stop:
                    self._triggered_auto_stop = True
                    fire_max = True
            else:
                take = mono[:remaining]
                self._chunks.append(np.array(take, dtype=np.float32, copy=True))
                self._total_samples += len(take)

                rms = compute_rms(take)
                if rms >= self._speech_threshold:
                    self._speech_seen = True
                    self._silence_samples = 0
                elif self._speech_seen and self._auto_stop_on_silence:
                    self._silence_samples += len(take)
                    silence_limit = int((self._vad_silence_ms / 1000.0) * self._capture_sr)
                    if self._silence_samples >= silence_limit and not self._triggered_auto_stop:
                        self._triggered_auto_stop = True
                        fire_silence = True

                if self._total_samples >= self._max_samples and not self._triggered_auto_stop:
                    self._triggered_auto_stop = True
                    fire_max = True

        if fire_silence and self._on_silence is not None:
            threading.Thread(target=self._on_silence, daemon=True).start()
        elif fire_max and self._on_max_duration is not None:
            threading.Thread(target=self._on_max_duration, daemon=True).start()

    def stop_and_take_pcm16k(self) -> tuple[np.ndarray, float]:
        """Close the stream, resample captured audio to 16 kHz mono float32, and wipe internal chunks."""
        with self._lock:
            self._stopped = True
            handle = self._handle
            self._handle = None
            chunks = self._chunks
            self._chunks = []
            src_sr = self._capture_sr

        if handle is not None:
            try:
                handle.stop()
            except Exception:  # noqa: BLE001
                pass
            try:
                handle.close()
            except Exception:  # noqa: BLE001
                pass

        if not chunks:
            return np.zeros(0, dtype=np.float32), 0.0

        joined = np.concatenate(chunks)
        for ch in chunks:
            ch.fill(0)
        duration_ms = (len(joined) / max(1, src_sr)) * 1000.0
        pcm_16k = resample_pcm_mono(joined, src_sr, TARGET_CAPTURE_SAMPLE_RATE)
        joined.fill(0)
        if len(pcm_16k) > MAX_CAPTURE_SAMPLES:
            pcm_16k = pcm_16k[:MAX_CAPTURE_SAMPLES]
        return pcm_16k, round(duration_ms, 1)

    def abort_and_wipe(self) -> None:
        pcm, _ = self.stop_and_take_pcm16k()
        if len(pcm) > 0:
            pcm.fill(0)
