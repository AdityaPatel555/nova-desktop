# NOVA — Local-First AI Desktop Operator

NOVA is an open-source (Apache 2.0), local-first AI desktop operator for Windows 11 built with **Tauri 2 + Rust + React/TypeScript**, a supervised **Python 3.13** intelligence service, and **Ollama (`qwen3.5:9b`)**.

> **Current Status:** Milestone 2 (M2 — Local AI Intelligence & Conversational System) complete on top of the M1 desktop foundation.  
> Planning and validation documents in `docs/planning/` and `docs/validation/` are preserved verbatim as the source of truth.

## Repository Structure

```text
D:\dev\nova/
├── apps/
│   ├── desktop/                    # Tauri 2 + React + TypeScript desktop app
│   │   ├── src/                    # Dark UI, Floating Orb, Compact Panel, Chat (GFM), Settings, Dashboard
│   │   └── src-tauri/              # Rust host, process supervisor, IPC v1.1, tray, shortcut, Win32 Job Object
│   └── intelligence/               # Python 3.13.14 intelligence service (dedicated .venv)
│       ├── nova/                   # app, ipc, models (Ollama /api/chat), chat, storage (SQLCipher+DPAPI), observability
│       └── tests/                  # Pytest unit, SQLCipher/DPAPI, cancellation & live qwen3.5:9b integration tests
├── packages/
│   └── contracts/                  # IPC v1.1 protocol spec, JSON Schemas, NDJSON examples
├── docs/
│   ├── adr/                        # Architectural Decision Records (ADR-001)
│   ├── planning/                   # Authoritative PRD, System Architecture, Blueprint, Decision Register
│   ├── validation/                 # M0.1, M0.2, M0.3 validation reports
│   ├── M1_IMPLEMENTATION_REPORT.md # M1 completion pointer
│   └── M2_IMPLEMENTATION_REPORT.md # M2 completion evidence, benchmarks, and checklist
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
- **Events:** `service.{ready,health_changed,shutting_down}`, `agent.event`, `conversation.{started,delta,completed,cancelled,failed}`.
- See `packages/contracts/PROTOCOL.md` and `packages/contracts/json-schema/` for full schemas.

## Encrypted Persistence & Model Configuration

- Conversations, messages, and settings persist in `%LOCALAPPDATA%\NOVA\data\nova.db` (overridable via `NOVA_DATA_DIR`), encrypted with `sqlcipher3` and unlocked using a Windows DPAPI-protected 256-bit key (`nova.key.dpapi`).
- Raw `qwen3.5:9b` internal chain-of-thought traces (`thinking`) remain separated from user-facing messages and are never emitted as ordinary conversation text.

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

## Known Limitations & M3 Dependencies

- **M2 Scope:** Live Orb states cover `idle`, `thinking`, and `error`; `listening`, `working`, and `speaking` remain labeled as future M3/M4 capabilities until tool execution and audio subsystems exist. Tasks, Memory, and Skills tabs remain scoped for M3, M5, and M6.
- **No Tool Execution Yet:** `ChatRequest.tools` / `ChatMessage.tool_calls` compatibility is preserved in the model adapter without executing desktop tools in M2.
- **Dev venv execution:** Python runs via `.venv`; packaged sidecar bundling is deferred to M8.
- **M3 Readiness:** M3 will implement supervised desktop tool execution, confirmation gates, and execution audit trails on top of M2's streaming core and SQLCipher storage.
