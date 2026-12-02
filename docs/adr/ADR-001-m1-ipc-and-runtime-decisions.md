# ADR-001: M1 IPC Protocol, Virtual Environment Launch, and Spec Reconciliations

**Status:** Accepted for M1  
**Date:** 2026-12-02  
**Context:** Reconciling differences discovered across `02-NOVA-System-Architecture.md`, `03-NOVA-Implementation-Blueprint.md`, `DECISION-REGISTER.md`, `NOVA_M0.3_ENVIRONMENT_REPORT.md`, and `M1-KICKOFF-PROMPT.md`.

## Decisions & Reconciliations

### 1. IPC Method Naming (`system.*` vs `service.*`)
- **Conflict:** `02-NOVA-System-Architecture.md` (§4.3) specifies `service.health` and `service.shutdown` while `M1-KICKOFF-PROMPT.md` (§3.D) requires `system.health`, `system.handshake`, and `agent.echo` plus graceful shutdown.
- **Decision:** Standardize M1 protocol v1.0 on `system.handshake`, `system.health`, `system.shutdown`, and `agent.echo`, while also registering `service.health` and `service.shutdown` as backward-compatible aliases in the Python dispatcher so future v0.1 domain modules remain aligned.

### 2. Python Runtime Execution Mode in M1
- **Conflict:** `02-NOVA-System-Architecture.md` (§2.1, §4.1) and `03-NOVA-Implementation-Blueprint.md` (M0.3) describe a packaged Python sidecar executable, whereas `M1-KICKOFF-PROMPT.md` (§3.C) instructs launching Python from the project's dedicated `.venv` without packaging into an executable in M1.
- **Decision:** Implement a `SidecarLaunchConfig` / runtime resolver abstraction in Rust (`apps/desktop/src-tauri/src/process_manager/`) that launches `apps/intelligence/.venv/Scripts/python.exe -m nova` in development while remaining ready to launch a packaged sidecar binary in M8 without changing supervisor or IPC code.

### 3. Protocol Framing, Size Limits, and Version Negotiation
- **Missing Detail:** Architecture §4.1 specifies NDJSON over stdin/stdout with bounded size and mandatory protocol version, without fixing exact constants.
- **Decision:**
  - `protocol_version`: `"1.0"` (SemVer `MAJOR.MINOR`; unknown major versions fail with `UNSUPPORTED_PROTOCOL_VERSION`).
  - `MAX_MESSAGE_BYTES`: `1_048_576` (1 MiB per NDJSON line).
  - Request correlation IDs: opaque non-empty strings (e.g. `req_<uuid>`).
  - Request timeout: `10_000 ms` default (configurable per request type).
  - Bounded restart policy: up to `3` automatic restarts within a `60s` sliding window with exponential backoff (`500 ms`, `1000 ms`, `2000 ms`), transitioning to `Failed` when exhausted until an explicit user restart.
  - Windows process-tree safety: assign the Python child process to a Windows Job Object configured with `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE` inside `platform::windows`.

### 4. M0.4–M0.7 Gate Deferral Status
- **Conflict:** `03-NOVA-Implementation-Blueprint.md` (§12) gates M1 on M0.4–M0.7, whereas `NOVA_M0.3_ENVIRONMENT_REPORT.md` declares `READY FOR M1` and `M1-KICKOFF-PROMPT.md` initiates M1 directly.
- **Decision:** Follow `M1-KICKOFF-PROMPT.md`: keep SQLCipher persistence, voice benchmarks, installer bundling, and full third-party SBOM/notices out of M1 runtime scope, noting `sqlcipher3 0.6.5` + FTS5 Windows compatibility is already validated in M0.3.

### 5. Ollama Base URL
- **Nuance:** `M1-KICKOFF-PROMPT.md` references `http://localhost:11434/api/tags` and `02-NOVA-System-Architecture.md` (§6.2) uses `http://127.0.0.1:11434`.
- **Decision:** Check `http://127.0.0.1:11434/api/tags` by default (configurable via `NOVA_OLLAMA_BASE_URL`, avoiding Windows `localhost` IPv6 resolution delays when Ollama binds IPv4) and accept `http://localhost:11434` seamlessly when configured.
