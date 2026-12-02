# NOVA — Local-First AI Desktop Operator

NOVA is an open-source (Apache 2.0), local-first AI desktop operator for Windows 11 built with **Tauri 2 + Rust + React/TypeScript**, a supervised **Python 3.13** intelligence service, and **Ollama (`qwen3.5:9b`)**.

> **Current Status:** Milestone 1 (M1 — Desktop Foundation & Python Intelligence Service) complete.  
> Planning and validation documents in `docs/planning/` and `docs/validation/` are preserved verbatim as the source of truth.

## Repository Structure

```text
D:\dev\nova/
├── apps/
│   ├── desktop/                    # Tauri 2 + React + TypeScript desktop app
│   │   ├── src/                    # Minimal dark UI, Floating Orb, Compact Panel, Dashboard
│   │   └── src-tauri/              # Rust host, process supervisor, IPC, tray, shortcut, Win32 Job Object
│   └── intelligence/               # Python 3.13.14 intelligence service (dedicated .venv)
│       ├── nova/                   # app, ipc, models (Ollama health), observability (stderr JSON logs)
│       └── tests/                  # Pytest unit & stream loop suite
├── packages/
│   └── contracts/                  # IPC v1.0 protocol spec, JSON Schemas, NDJSON examples
├── docs/
│   ├── adr/                        # Architectural Decision Records (ADR-001)
│   ├── planning/                   # Authoritative PRD, System Architecture, Blueprint, Decision Register
│   ├── validation/                 # M0.1, M0.2, M0.3 validation reports
│   └── M1_IMPLEMENTATION_REPORT.md # M1 completion evidence and checklist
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

## Rust ↔ Python IPC Protocol (`v1.0`)

- **Transport:** UTF-8 newline-delimited JSON (NDJSON) over supervised `stdin`/`stdout`.
- **Logs:** Strictly on `stderr` as redacted single-line JSON (`stdout` is reserved exclusively for IPC).
- **Limits:** `1,048,576` bytes max per message line; `10,000 ms` default request timeout; major-version compatibility check (`1.x`).
- **M1 Methods:** `system.handshake`, `system.health` (alias `service.health`), `agent.echo`, `system.shutdown` (alias `service.shutdown`).
- **Events:** `service.ready`, `agent.event`, `service.shutting_down`.
- See `packages/contracts/PROTOCOL.md` and `packages/contracts/json-schema/` for full schemas.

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
- `NOVA_PYTHON_PATH` / `NOVA_INTELLIGENCE_DIR` (optional overrides for dev Python path)

## Testing Commands

```powershell
# Python unit & IPC stream tests
D:\dev\nova\apps\intelligence\.venv\Scripts\pytest.exe -v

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

## Known Limitations & M2 Dependencies

- **M1 Scope:** Orb states `listening`, `thinking`, `speaking` are simulated (no mic/Whisper/Kokoro until M4). Tasks, Memory, and Skills dashboard tabs are M1 navigation placeholders for M3, M5, and M6.
- **No model inference yet:** M1 verifies Ollama `/api/tags` and `qwen3.5:9b` availability without running chat completions or pulling models.
- **Dev venv execution:** Python runs via `.venv` in M1; packaged sidecar bundling is deferred to M8.
- **M2 Readiness:** M2 will build `ModelProvider` and the streaming Ollama `/api/chat` adapter on top of the M1 IPC contract (`conversation.submit`, `conversation.delta`, `conversation.completed`).
