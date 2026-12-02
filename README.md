# NOVA — Local-First AI Desktop Operator

NOVA is an open-source (Apache 2.0), local-first AI desktop operator for Windows 11 built with **Tauri 2 + Rust + React/TypeScript**, a supervised **Python 3.13** intelligence service, and **Ollama (`qwen3.5:9b`)**.

> **Current Status:** Milestone 4 (M4 — Voice Interaction & Local Speech Engine) complete on `feat/m4-voice-interaction` on top of M0–M3 (`feat/m3-agent-execution` PR #1).  
> Planning and validation documents in `docs/planning/` and `docs/validation/` are preserved verbatim as the source of truth.

## Repository Structure

```text
D:\dev\nova/
├── apps/
│   ├── desktop/                    # Tauri 2 + React + TypeScript desktop app
│   │   ├── src/                    # Dark UI, Floating Orb (M4 live states), Compact Voice Panel, Chat (GFM), Tasks & Approvals, Settings
│   │   └── src-tauri/              # Rust host, process supervisor, PermissionBroker, IPC v1.1 + voice commands, tray, shortcut, Job Object
│   └── intelligence/               # Python 3.13.14 intelligence service (dedicated .venv)
│       ├── nova/                   # app, ipc, models (Ollama), chat, agent, tools (15 typed tools), voice (STT/TTS/wake-word), security, storage
│       └── tests/                  # Pytest unit, security/junction, SQLCipher v3, audio/STT/TTS, and live qwen3.5:9b tests
├── packages/
│   └── contracts/                  # IPC v1.1 protocol spec, JSON Schemas (v1.0 + M2 + M3), NDJSON examples
├── docs/
│   ├── adr/                        # Architectural Decision Records (ADR-001)
│   ├── architecture/               # M3 Agent Execution Architecture
│   ├── planning/                   # Authoritative PRD, System Architecture, Blueprint, Decision Register
│   ├── security/                   # M3 Permission & Security Architecture
│   ├── validation/                 # M0.1, M0.2, M0.3 validation reports
│   ├── M1_IMPLEMENTATION_REPORT.md # M1 completion pointer
│   ├── M2_IMPLEMENTATION_REPORT.md # M2 completion evidence
│   ├── M3_IMPLEMENTATION_REPORT.md # M3 autonomous agent report, benchmarks, and verification
│   └── M4_IMPLEMENTATION_REPORT.md # M4 local voice engine benchmarks, privacy controls, and hardware validation
├── scripts/                        # dev.ps1 launcher and M0.2 test-qwen-tool-roundtrip.ps1
├── .env.example                    # Non-secret environment configuration template
├── LICENSE                         # Apache License 2.0
└── rust-toolchain.toml             # Pinned Rust stable toolchain (rustfmt + clippy)
```

## Development Setup

### Prerequisites
- Windows 11 (64-bit)
- Rust stable (`stable-x86_64-pc-windows-msvc`) + Visual Studio Build Tools 2022 / Windows 11 SDK
- Node.js (`v26+`) and `pnpm` (`12+`)
- Python `3.13.14`
- Local Ollama (`http://localhost:11434`) with `qwen3.5:9b` installed

### 1. Python Intelligence Service (`.venv`)

```powershell
cd D:\dev\nova\apps\intelligence
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

### 2. Desktop Application Dependencies

```powershell
cd D:\dev\nova\apps\desktop
pnpm install
```

## Launching NOVA

```powershell
powershell -ExecutionPolicy Bypass -File D:\dev\nova\scripts\dev.ps1
```

Or directly:

```powershell
cd D:\dev\nova\apps\desktop
pnpm tauri dev
```

Or run the built release executable:

```powershell
D:\dev\nova\apps\desktop\src-tauri\target\release\nova_desktop.exe
```

## Rust ↔ Python IPC Protocol (`v1.1`)

- **Transport:** UTF-8 newline-delimited JSON (NDJSON) over supervised `stdin`/`stdout`.
- **Logs:** Strictly on `stderr` as redacted single-line JSON (`stdout` is reserved exclusively for IPC).
- **Limits:** `1,048,576` bytes max per message line; `10,000 ms` default request timeout; major-version compatibility check (`1.x`).
- **M1 Methods:** `system.handshake`, `system.health` (alias `service.health`), `agent.echo`, `system.shutdown` (alias `service.shutdown`).
- **M2 Methods:** `conversation.{list,create,get,rename,delete,submit,cancel}`, `settings.{get,update}`, `models.inspect`.
- **M3 Methods:** `agent.{submit,cancel,get,list,authorize,emergency_stop}`, `tools.list`, `workspace.{sync_roots,get_roots}`.
- **M4 Methods:** `voice.{devices.list,input.configure,output.configure,recording.start,recording.stop,recording.cancel,transcription.cancel,speech.speak,speech.stop,wake_word.configure,status.get,audio.test}`.
- **Events:** `service.{ready,health_changed,shutting_down}`, `agent.event`, `conversation.{started,delta,completed,cancelled,failed}`, `task.{created,plan_ready,progress,awaiting_approval,completed,failed,cancelled}`, `agent.{authorization_requested,permission_denied,emergency_stopped}`, `voice.{state.changed,devices.updated,transcript.partial,transcript.final,speech.started,speech.chunk,speech.completed,speech.cancelled,conversation.updated,error}`.
- See `packages/contracts/PROTOCOL.md` and `packages/contracts/json-schema/` for full schemas.

## Encrypted Persistence & Permission Authority

- Conversations, messages, settings, tasks, plan steps, sanitized tool invocations, approval decisions, and audit events persist in `%LOCALAPPDATA%\NOVA\data\nova.db` (`NOVA_DATA_DIR`), encrypted with `sqlcipher3` and unlocked with a Windows DPAPI-protected key (`nova.key.dpapi`).
- The Rust host owns approved workspace roots (`approved_roots.json`), `emergency_stop` state, and authoritative `PermissionBroker` evaluation before Python executes any registered tool.
- Raw `qwen3.5:9b` internal chain-of-thought traces (`thinking`) remain separated from user-facing messages and ledger outputs.

## Process Lifecycle & Supervision

1. Rust host discovers `apps/intelligence/.venv/Scripts/python.exe -m nova` and spawns it with `CREATE_NO_WINDOW`.
2. On Windows, the child is attached to a Win32 Job Object (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`) to prevent orphaned processes.
3. Host executes `system.handshake` followed by `system.health` (checking Ollama `/api/tags` and `qwen3.5:9b`).
4. Periodic health checks run every `15s`. Unexpected exits trigger bounded restarts (`3` attempts within `60s` with `500 ms` / `1000 ms` / `2000 ms` backoff), halting in `Failed` if exhausted.
5. On app quit, Rust sends `system.shutdown` (`3s` grace timeout), waits for clean exit, and drops the Job Object.

## Environment Configuration

Copy `.env.example` to `.env` locally (never commit `.env`):
- `NOVA_OLLAMA_BASE_URL` (default `http://localhost:11434`)
- `NOVA_OLLAMA_MODEL` (default `qwen3.5:9b`)
- `NOVA_OLLAMA_TIMEOUT_SEC` (default `3`)
- `NOVA_GLOBAL_SHORTCUT` (default `Ctrl+Shift+Space`)
- `NOVA_LOG_LEVEL` (default `INFO`)
- `NOVA_PYTHON_PATH` / `NOVA_INTELLIGENCE_DIR` / `NOVA_DATA_DIR` (optional overrides for dev paths)

## Testing Commands

```powershell
# Python unit, SQLCipher/DPAPI, cancellation & live qwen3.5:9b tests
cd D:\dev\nova\apps\intelligence
.\.venv\Scripts\pytest.exe tests -v

# Frontend type check, unit tests, and production build
cd D:\dev\nova\apps\desktop
pnpm typecheck
pnpm test
pnpm build

# Rust format, lint, check, unit tests, and cross-process integration tests
cd D:\dev\nova\apps\desktop\src-tauri
cargo fmt --check
cargo clippy --all-targets -- -D warnings
cargo test -- --nocapture
```

## Known Limitations & Next Milestone Scope

- **M4 Scope & Wake-Word Availability:** Local CPU INT8 STT (`faster-whisper small.en`/`base.en`/`tiny.en`) and local CPU ONNX TTS (`kokoro-v1.0.int8.onnx`) run offline via `%LOCALAPPDATA%\NOVA\models\`. Microphone access starts disabled by default (`microphone_enabled=false`) and no raw audio is persisted or sent over IPC. `"Hey NOVA"` wake-word listening remains unavailable until a verified open-source `"Hey NOVA"` ONNX model is trained or configured by the user. Memory and Skills dashboard tabs remain scoped for M5 and M6.
- **Dev venv execution:** Python runs via `.venv`; packaged sidecar bundling and production installers are deferred to M8.
- **M5 Readiness:** M5 will implement persistent encrypted memory and inspectable Context Capsules in SQLCipher (`nova.db`).
