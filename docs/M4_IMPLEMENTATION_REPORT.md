# NOVA — M4 Implementation & Verification Report

**Milestone:** M4 — Voice Interaction & Local Speech Engine  
**Branch:** `feat/m4-voice-interaction` (branched cleanly from `a80733e`, preserving `main` and open PR `#1`)  
**Total Additional Monetary Cost:** ₹0 (100% local, open-source components and offline weights)

---

## 1. Executive Summary

Milestone 4 (M4) adds a fully local, privacy-preserving voice interaction and speech synthesis subsystem to NOVA without cloud dependencies, paid APIs, or GPU VRAM contention with `qwen3.5:9b`.

### End-to-End Voice Pipeline
1. **Explicit Opt-In Microphone Capture:** `SoundDeviceBackend` + `BoundedAudioCaptureSession` (single mic owner, WASAPI/MME/DirectSound/WDM-KS discovery, RMS energy VAD, `max_record_sec <= 30`, in-memory PCM zeroing on cancel/error/completion).
2. **Local STT:** `SttEngine` running `faster-whisper` (`small.en` default, `base.en`/`tiny.en`/`base`/`small` selectable) on **CPU INT8** (`cpu_threads=4`).
3. **M2 Chat & M3 Agent Routing:** Spoken user prompts feed normal `ChatService` or `AgentEngine` (`qwen3.5:9b`), persisting clean user/assistant turns into encrypted SQLCipher `nova.db` and enforcing the Rust `PermissionBroker` and `emergency_stop`.
4. **Sanitized Chunked TTS:** `TtsEngine` filters markdown/code/thinking artifacts via `sanitize_text_for_speech`, splits text into short word-safe chunks (`first_chunk_max=140`), synthesizes via **`kokoro-v1.0.int8.onnx` (`CPUExecutionProvider`)**, and streams playback with instant cancellation & memory zeroing.
5. **Desktop UI & State Machine:** `VoiceStateMachine` drives live M4 Orb states (`recording`, `transcribing`, `speaking`, `listening`, `interrupted`, `error`, `idle`), `CompactPanel` push-to-talk / interrupt / route controls, and `VoiceSettingsCard` (SQLCipher schema migration `003_m4_voice_preferences`).

---

## 2. Architecture & Security Design

### Preserved M0–M3 Boundaries
- **No Raw Audio Over NDJSON IPC:** Audio capture, buffering, STT, and TTS playback execute inside the supervised Python `VoiceService`. Only compact JSON control commands, status snapshots, device metadata, and text transcripts/events cross stdin/stdout NDJSON (`PROTOCOL_VERSION = "1.1"`, capability `voice-local-stt-tts`).
- **No Raw Audio Stored in SQLCipher or Disk:** `nova.db` migration `003_m4_voice_preferences` stores user voice preferences only (`voice_enabled`, `microphone_enabled`, device IDs/names, `stt_model`, `tts_voice`, `tts_speed`, `auto_speak_responses`, `wake_word_enabled`, `vad_silence_ms`, `max_record_sec`). Raw NumPy PCM arrays are clipped in-place and wiped (`pcm.fill(0)`) in `finally` paths.
- **Privacy Defaults:** `microphone_enabled` defaults to `False` (`voice.recording.start` fails closed with `MICROPHONE_DISABLED`), and `wake_word_enabled` defaults to `False` (never silently activated on startup).
- **Emergency Stop & Lifecycle Cleanliness:** Rust `emergency_stop_agent` and `system.shutdown` propagate immediately to `VoiceService`, aborting capture/STT/TTS threads and waiting cleanly for worker exit.

### Honest Wake-Word Gate (`openWakeWord`)
- Auditing `openwakeword-0.6.0` confirmed its bundled registry contains `alexa`, `hey_mycroft`, `hey_jarvis`, `hey_rhasspy`, `timer`, and `weather`, with **no `"Hey NOVA"` model bundled** and distinct non-code model licensing terms.
- Therefore `OpenWakeWordAdapter` reports `available=False` (`license_status="model_missing"`) unless a verified local custom `.onnx` model path is explicitly supplied. Push-to-Talk UI and the global shortcut (`Ctrl+Shift+Space`) serve as the primary reliable triggers, and `SettingsPanel` surfaces this availability honestly.

---

## 3. Selected Speech Engines, Licenses & Local Model Inventory

| Component | Package / Artifact | Version / Variant | License | Compute Target | Staged Path (`%LOCALAPPDATA%\NOVA\models\...`) |
|---|---|---|---|---|---|
| **Audio I/O** | `sounddevice` (PortAudio) | `0.5.6` | MIT | Windows Host Audio | Built-in wheel |
| **Signal DSP** | `numpy`, `scipy` | `2.5.5`, `1.18.1` | BSD-3-Clause | CPU | Built-in wheel |
| **STT Engine** | `faster-whisper` + `ctranslate2` | `1.2.1` + `4.9.1` | MIT | CPU (`INT8`, 4 threads) | `stt/small.en` (`463.6 MB`), `stt/base.en` (`140.9 MB`) |
| **TTS Engine** | `kokoro-onnx` + `onnxruntime` | `0.6.1` + `1.32.0` | MIT | CPU (`CPUExecutionProvider`) | `tts/kokoro-v1.0.int8.onnx` (`88.1 MB`) + `tts/voices-v1.0.bin` (`26.9 MB`) |
| **TTS Weights** | Kokoro-82M INT8 ONNX | `v1.0.int8` (54 voices, e.g., `af_heart`) | Apache-2.0 | CPU | `719.5 MB` total staged models |
| **Wake-Word** | `openwakeword` (gated interface) | `0.6.0` | Apache-2.0 (code) | CPU | Requires user custom `.onnx` |

---

## 4. Hardware Benchmark & Selection Rationale

Benchmarked on the target Windows 11 laptop (`Intel Core i7-13620H`, `23.64 GB RAM`, `NVIDIA GeForce RTX 5050 Laptop GPU 8 GB`) with **`qwen3.5:9b` loaded in Ollama**:

- **TTS Comparison:**
  - `kokoro-v1.0.onnx` (`310.5 MB` FP32): `first_gen=4.98s`, `subsequent_avg=0.60s`, `RTF=0.703`.
  - **`kokoro-v1.0.int8.onnx` (`88.1 MB` INT8 + `26.9 MB` voices)**: offline load `0.545s`, RSS `+122.7 MB`, `first_gen=0.748s`, `subsequent_avg=0.594s`, **`RTF=0.220`** -> **Selected** (`6.6x` faster cold generation, `4.5x` faster real-time factor).
- **STT Comparison (`faster-whisper` CPU INT8):**
  - `tiny.en` (`74.5 MB`): load `0.470s`, RSS `+91.6 MB`, avg `0.247s`.
  - `base.en` (`140.9 MB`): load `0.309s`, RSS `+121.3 MB`, avg `0.472s`.
  - **`small.en` (`463.6 MB`)**: load `0.902s`, RSS `+308.2 MB`, first/avg `1.460s` / `1.373s`, highest accuracy/punctuation -> **Selected default** (`base.en` and `tiny.en` exposed in Voice Settings for lower-latency machines).
- **GPU VRAM Headroom:** Baseline idle VRAM `959 / 8151 MB`; with `qwen3.5:9b` + CPU `faster-whisper small.en` + CPU `kokoro-v1.0.int8.onnx` active concurrently: **`7313 / 8151 MB`** (`~838 MB` VRAM headroom preserved, zero CUDA allocation from speech engines).

---

## 5. Verification Evidence (All Checks Re-Run After Final Code Edit)

| Suite / Check | Scope & Conditions | Observed Result |
|---|---|---|
| **Python Full Test Suite** (`pytest tests -v`) | M1, M2, M3 (security, SQLCipher, sandbox, live `qwen3.5:9b` chat + agent), and M4 (contracts, DB v3 migration, state machine, live Windows device enumeration, Whisper STT, Kokoro TTS, wake-word gate, `VoiceService` IPC) | **76 passed, 0 failed, 0 skipped** (`72.70s`) |
| **Rust Formatting & Linting** (`cargo fmt --check`, `cargo clippy --all-targets -- -D warnings`) | Entire `apps/desktop/src-tauri` crate (`src/` + integration tests) | **Passed (`0` warnings/errors)** |
| **Rust Unit Tests** (`cargo test --lib`) | Protocol parser, M4 voice contracts, PermissionBroker | **4 passed, 0 failed** |
| **Rust Cross-Process Integration** (`cargo test --test supervisor_integration -- --test-threads=1`) | Sidecar lifecycle, crash restart, M2 Ollama streaming/cancel, M3 Qwen E2E + approval broker, **M4 voice privacy/devices/wake-word rejection/speaker test/SQLCipher persistence** | **6 passed, 0 failed** (`93.35s`) |
| **Frontend Checks** (`pnpm typecheck`, `pnpm test`, `pnpm build`) | TypeScript strict check, Vitest + Testing Library M1–M4 UI tests, Vite production bundle | **8 passed (`App.test.tsx`), build succeeded (`323ms`)** |
| **Tauri Production Binary** (`pnpm tauri build --no-bundle`) | Full desktop release build (`nova_desktop.exe`) + live launch smoke check (`msedgewebview2.exe` + `python.exe` child processes spawned, `0` stray processes after exit) | **Built cleanly (`27.78s`), `0` stray processes** |
| **Live Windows Hardware & Speech E2E** (`Microphone Array`, `Headphones (realme Buds Air7)`, `small.en`, `qwen3.5:9b`, `kokoro-v1.0.int8.onnx`) | Real mic level (`rms=0.00019`, `400.0ms`, `passed=true`), recording cancel (`cancelled=true`), Kokoro->Whisper exact transcript (`1421.9ms`), real `qwen3.5:9b` answer persisted (`2` SQLCipher messages), live speaker playback + mid-speech `stop_speech` interruption (`0.24ms`) | **All pipeline stages verified end-to-end** |

---

## 6. Commit Progression on `feat/m4-voice-interaction`

- `3e5d59e` `feat(voice): define M4 contracts, SQLCipher v3 voice preferences, and state machine`
- `0b588e3` `feat(stt): add Windows audio device management, VAD capture, and faster-whisper STT`
- `70bd416` `feat(tts): integrate local Kokoro ONNX chunked TTS and wake-word interface`
- `f77a7a2` `feat(ipc): wire VoiceService into IPC dispatcher with M2/M3 bridging`
- `2f3c95c` `feat(rust): expose M4 voice IPC commands and integration verification`
- `f77ac9c` `feat(ui): add M4 compact voice controls, Orb states, and Voice Settings`

---

## 7. Known Scope Boundaries & Limitations

- Live microphone capture tests verified hardware capture/RMS/buffers cleanly in automated checks without requiring synthetic acoustics through physical speakers into the mic; acoustic-loop speech accuracy was measured by resampling real Kokoro `24 kHz` speech PCM to `16 kHz` and transcribing through `faster-whisper small.en`.
- `"Hey NOVA"` custom wake-word detection remains disabled by default until a verified open-source `"Hey NOVA"` wake-word ONNX model is trained or explicitly configured by the user.
- Closing the main desktop window preserves NOVA's M1 tray-resident behavior (`hide` on window close); `Quit NOVA` in the system tray triggers clean `system.shutdown` and Job Object cleanup.
