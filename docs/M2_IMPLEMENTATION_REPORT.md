# NOVA M2 Implementation & Verification Report

**Milestone:** M2 — Local AI Intelligence & Conversational System  
**Repository:** `D:\dev\nova`  
**Branch:** `main`  
**Date:** 2026-12-02  
**Verdict:** **READY FOR M2 SIGN-OFF** (₹0 additional spend; local Ollama `qwen3.5:9b` + encrypted SQLCipher/DPAPI verified end-to-end)

---

## 1. Executive Summary

Milestone 2 transforms NOVA from the M1 supervised desktop foundation into an operational local-first conversational AI assistant powered by Ollama (`qwen3.5:9b`). Preserving every M1 boundary (`React/TypeScript → Tauri 2 Rust host → supervised Python 3.13.14 service → Ollama HTTP API`), M2 adds:

1. **Real Qwen streaming conversation engine** (`POST /api/chat`, `stream: true`) with explicit Normal (`think: false`) vs Thinking (`think: true`) mode separation that keeps raw internal chain-of-thought out of user-facing chat text.
2. **Progressive streaming and structured cancellation** (`conversation.submit`, `conversation.delta`, `conversation.completed`, `conversation.cancelled`, `conversation.failed`, `conversation.cancel`) using non-blocking background worker threads and socket-closing `CancellationToken` abort hooks.
3. **Encrypted persistent conversation storage** backed by `sqlcipher3==0.6.5` (SQLCipher 4.20.0 community / AES encryption + FTS5 full-text search) and Windows DPAPI (`CryptProtectData` / `CryptUnprotectData`), with fail-closed key handling and encrypted backup support.
4. **Conversational UI and Model Settings** in the Tauri desktop app (`ChatPanel`, `MarkdownContent` with `react-markdown` + GFM tables/code blocks, `SettingsPanel`, and updated `CompactPanel`), while keeping M1's `Overview`, `Tasks`, `Memory`, `Skills`, system tray, global shortcut (`Ctrl+Shift+Space`), and real Orb state transitions (`Idle`, `Thinking`, `Error`; M3/M4 states labeled future).

---

## 2. Existing M1 Components Preserved

No M1 commits were rewritten (`08302e4` through `2fad4dc` remain intact in Git history). Preserved M1 components include:

- **Process Supervisor & Lifecycle (`apps/desktop/src-tauri/src/lifecycle/`, `process_manager/`):** `CREATE_NO_WINDOW` child spawn, Win32 Job Object (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`), startup `system.handshake` + `system.health`, `15s` health monitoring loop, bounded restarts (`3` attempts in `60s`), and clean `system.shutdown` on quit.
- **System Tray & Global Shortcut (`apps/desktop/src-tauri/src/lib.rs`, `commands/mod.rs`):** Tray Show/Hide/Restart/Quit menu and `Ctrl+Shift+Space` toggle visibility command.
- **IPC Transport & Diagnostics:** NDJSON over `stdin`/`stdout`, redacted JSON logging strictly on `stderr`, and `agent.echo`.
- **Dashboard Navigation & Visual Identity:** Dark shell, floating `NovaOrb` component, Compact Orb Panel toggle, and `Overview` (`agent.echo` diagnostics), `Tasks`, `Memory`, and `Skills` tabs.

---

## 3. Architecture Changes

| Layer | M1 Baseline | M2 Extension |
|---|---|---|
| **IPC Protocol** | `v1.0` (`system.*`, `agent.echo`) | `v1.1` (backward-compatible `MAJOR = 1`), adding `conversation.*`, `settings.*`, `models.inspect`, and `conversation.{started,delta,completed,cancelled,failed}` |
| **Python Runtime** | Synchronous request/response dispatch loop | Added `ChatService` background daemon threads (`nova-chat-<sid>`) so `stdin` remains responsive to `conversation.cancel` and `system.shutdown` during token generation |
| **Provider Abstraction** | `check_ollama_availability` (`/api/tags`) | Added `ModelProvider` protocol (`nova/models/provider.py`), `OllamaProvider` (`/api/chat`, `/api/show`), `ChatRequest`/`ChatMessage` (preserving optional `tools` / `tool_calls` compatibility for M3 without executing actions in M2) |
| **Storage** | Unimplemented / reserved | Added `nova/storage/`: DPAPI key protector, versioned SQLCipher migrations, FTS5 search triggers, fail-closed key loader, and startup interrupted-stream recovery |
| **Rust Host** | Fixed M1 methods | Added generic `Supervisor::call_ipc<T>` and 10 typed M2 Tauri commands; avoided retaining high-volume `conversation.delta` events in `recent_events` while still forwarding all events via `nova://service-event` |
| **Frontend State** | `Overview` default tab, simulated orb preview buttons | `Chat` default tab, `Settings` tab, live orb driven by real active streaming session / service errors (`Idle`, `Thinking`, `Error`), GFM Markdown streaming renderer, real conversation persistence & search |

---

## 4. Features Implemented

- **Feature A — Real Qwen Conversation Engine:** Streaming `POST http://localhost:11434/api/chat` against `qwen3.5:9b`, Normal vs Thinking mode, strict filtering of `message.thinking` from assistant text output, and typed error mapping (`OLLAMA_UNREACHABLE`, `MODEL_NOT_FOUND`, `GENERATION_TIMEOUT`, `STREAM_INTERRUPTED`, `OLLAMA_MALFORMED_RESPONSE`).
- **Feature B — Streaming Responses:** Immediate user message persistence, session-correlated deltas (`session_id`, `chunk_index`), Markdown + GFM rendering (`tables`, fenced code blocks, lists, inline code, links), and token/duration completion metadata.
- **Feature C — Conversation Management:** Auto-create conversation on first submit, `New Conversation` draft reset or explicit creation, switch conversations, inline rename, delete with two-step confirmation (`Delete chat?` → `Confirm`/`Cancel`), timestamps, FTS5/title search, and restart history restoration.
- **Feature D — Encrypted Persistent Storage:** SQLCipher database (`nova.db`) + DPAPI key blob (`nova.key.dpapi`) in `%LOCALAPPDATA%\NOVA\data` (or `NOVA_DATA_DIR`), versioned migrations, CASCADE delete, and `sqlcipher_export` encrypted backup method.
- **Feature E — Context Management:** `prepare_chat_messages` token estimator (~3 chars/token + framing overhead), reserving response headroom (`min(1024, max(256, context_length // 4))`) inside the `4096` default context budget, keeping whole recent turns and dropping failed/empty messages.
- **Feature F — Stop Generation & Cancellation:** `Stop generation` button triggers `cancel_conversation_generation` → `conversation.cancel` → `CancellationToken.cancel()` → socket `shutdown(SHUT_RDWR)` + `close()`, preserving any partial text with `cancelled` status and blocking concurrent generations on the same conversation (`CONVERSATION_BUSY`).
- **Feature G — Real Orb States:** Driven live by active generation sessions (`Thinking` / `Idle`) and host/service failures (`Error`), while keeping `Listening`, `Working`, and `Speaking` documented as future M3/M4 capabilities without voice simulation.
- **Feature H — Model Settings:** `SettingsPanel` displays active provider (`ollama`), installed models selector, Ollama connectivity/install status badge, `Test Connectivity` (`/api/show` capability/quantization/context inspection), validated settings persistence (`512–32768` context length, `0.0–2.0` temperature, `keep_alive`, `http://`/`https://` host, default thinking toggle, system prompt). Cloud providers remain disabled.
- **Feature I — Error Handling & Startup Recovery:** Distinguishes `completed`, `cancelled`, `incomplete`, and `failed`; marks leftover `streaming` rows as `incomplete` (`mark_interrupted_streams()`) after ungraceful shutdowns; handles DB/key errors in degraded mode without crashing the service supervisor; fixed a live-discovered React 19 `StrictMode` mount-cleanup bug where `loadedOnceRef` skipped initial history restoration.

---

## 5. Files Created or Modified

### Contracts
- `packages/contracts/PROTOCOL.md` (updated to v1.1)
- `packages/contracts/json-schema/m2-chat.schema.json` (new)

### Python Intelligence Service (`apps/intelligence/`)
- `pyproject.toml`, `requirements.lock` (added `sqlcipher3==0.6.5`)
- `nova/ipc/protocol.py` (v1.1 envelopes, error codes, M2 Pydantic request/response models)
- `nova/ipc/dispatcher.py` (10 new M2 method handlers + database/provider error handling)
- `nova/app/server.py` (DB open/migration/interrupted-stream recovery on startup, degraded fallback on DB/key error, clean generation cancel + DB close on exit)
- `nova/models/provider.py` (new: `ModelProvider`, `CancellationToken`, `ChatMessage`, `ChatRequest`, `StreamChunk`, `ProviderError`)
- `nova/models/ollama.py` (added `inspect_ollama_model` and `OllamaProvider.stream_chat`)
- `nova/chat/__init__.py`, `nova/chat/context.py`, `nova/chat/service.py` (new)
- `nova/storage/__init__.py`, `nova/storage/keyring_dpapi.py`, `nova/storage/migrations.py`, `nova/storage/database.py`, `nova/storage/repository.py` (new)
- Tests: `tests/test_storage_sqlcipher.py`, `tests/test_ollama_chat_and_context.py`, `tests/test_chat_service_and_cancellation.py` (new); `tests/test_dispatcher.py`, `tests/test_server_and_logging.py` (updated for v1.1)

### Rust Desktop Host (`apps/desktop/src-tauri/`)
- `src/ipc/mod.rs`, `src/lifecycle/mod.rs`, `src/commands/mod.rs`, `src/lib.rs` (M2 types, generic `call_ipc<T>`, 10 Tauri commands, delta non-retention optimization)
- `tests/supervisor_integration.rs` (updated to `1.1`, isolated `TempDataGuard` via `NOVA_DATA_DIR`, added `m2_rust_python_ollama_streaming_persistence_and_cancel`)

### React / TypeScript Desktop UI (`apps/desktop/`)
- `package.json`, `pnpm-lock.yaml` (added `react-markdown`, `remark-gfm`)
- `src/types/nova.ts`, `src/lib/tauri.ts` (updated with M2 types & Tauri command bindings)
- `src/features/chat/MarkdownContent.tsx`, `src/features/chat/ChatPanel.tsx`, `src/features/settings/SettingsPanel.tsx` (new)
- `src/features/orb/CompactPanel.tsx`, `src/app/App.tsx`, `src/test/setup.ts`, `src/app/App.test.tsx` (updated)

### Documentation
- `docs/M2_IMPLEMENTATION_REPORT.md` (this report)

### Antigravity Plugins, Skills, and MCP Tools Actually Used
- **`context7` MCP (`resolve-library-id`, `query-docs`):** Used during UI Markdown setup to check `react-markdown` + `remark-gfm` v10 API compatibility (`/remarkjs/react-markdown`), avoiding deprecated v8 patterns.
- **`agy-fast` MCP (`batch_search`, `apply_edits`, `run_checks`):** Used for fast parallel search, read-only Git queries, and batched `pytest` / `pnpm` verification.
- **Native Windows / CLI toolchains:** `UIAutomationClient` + Win32 `PrintWindow` (for live HWND screenshot & automated WebView2 UI E2E testing inside the isolated desktop), `pytest`, `pnpm`/`tsc`/`vitest`/`vite`/`tauri`, `cargo`/`rustfmt`/`clippy`, `ollama`, and `git`.
- **Skipped / Not Installed:** Paid plugins or external services (prohibited by ₹0 constraint); standalone browser automation was intentionally skipped because `nova_desktop.exe` renders inside native Windows WebView2 rather than a standalone browser URL.

---

## 6. Dependencies Added and Why

| Ecosystem | Package & Version | License | Purpose in M2 | Cost |
|---|---|---|---|---|
| Python (`apps/intelligence`) | `sqlcipher3==0.6.5` (SQLCipher `4.20.0 community`, SQLite `3.54.1`) | BSD-style / OSS | Authenticated encrypted SQLite persistence at rest + built-in FTS5 support | ₹0 |
| Frontend (`apps/desktop`) | `react-markdown@10.1.0` | MIT | Safe declarative React Markdown rendering without `dangerouslySetInnerHTML` | ₹0 |
| Frontend (`apps/desktop`) | `remark-gfm@4.0.1` | MIT | GitHub Flavored Markdown tables, strikethrough, task lists, autolinks | ₹0 |

No new Rust crates, no cloud SDKs, and no duplicate Ollama models were added.

---

## 7. Database Schema and Encryption Implementation

### Key Protection (`nova/storage/keyring_dpapi.py`)
- Uses Windows DPAPI (`crypt32.CryptProtectData` / `CryptUnprotectData` with `CRYPTPROTECT_UI_FORBIDDEN = 0x01`) via `ctypes` to wrap a 256-bit (`32`-byte) CSPRNG master key into `nova.key.dpapi` (observed size `312` bytes on disk in live run).
- Stored outside the Git repository in `%LOCALAPPDATA%\NOVA\data\nova.db` and `nova.key.dpapi` (overridable via `NOVA_DATA_DIR` for isolated testing).
- **Fail-closed safety:** If `nova.db` already exists and is non-empty while `nova.key.dpapi` is missing/empty/corrupt, `load_or_create_master_key_hex()` raises `EncryptionKeyError` and refuses to overwrite the existing database.

### SQLCipher Schema (`nova/storage/migrations.py`) — Version `1` (`001_initial_m2`)
- `schema_migrations(version PK, name, applied_at)`
- `conversations(id PK, title, created_at, updated_at, model, provider, thinking_enabled)`
- `messages(id PK, conversation_id FK CASCADE, role CHECK('system'|'user'|'assistant'), content, created_at, status CHECK('streaming'|'completed'|'cancelled'|'failed'|'incomplete'), prompt_tokens, completion_tokens, total_duration_ms, model, error_message)`
- `messages_fts` (`USING fts5(message_id UNINDEXED, conversation_id UNINDEXED, content)`) maintained by `AFTER INSERT`, `AFTER UPDATE OF content`, and `AFTER DELETE` triggers
- `conversation_settings(conversation_id PK FK CASCADE, thinking_enabled, context_length, temperature, system_prompt)`
- `model_preferences(id PK CHECK(id = 1), provider, model, host, context_length, keep_alive, temperature, thinking_enabled, system_prompt, updated_at)` seeded with `('ollama', 'qwen3.5:9b', 'http://localhost:11434', 4096, '2m', 0.7, 0, DEFAULT_SYSTEM_PROMPT, now)`
- Encrypted at rest via `PRAGMA key = "x'<64-hex>'"`, verified with `SELECT count(*) FROM sqlite_master;`, foreign keys enabled (`PRAGMA foreign_keys = ON;`), WAL journal mode (`PRAGMA journal_mode = WAL;`), plus `sqlcipher_export` encrypted backup support (`EncryptedDatabase.create_encrypted_backup`).
- Confirmed in both `pytest` (`test_dpapi_roundtrip_and_fail_closed_when_key_missing`) and the live WebView2 test (`nova.db` `69,632` bytes, header != `"SQLite format 3"`).

---

## 8. Ollama Integration Details

- **Endpoints used:**
  - `GET /api/tags` — server health and installed model enumeration (`DEFAULT_TIMEOUT_SEC = 3.0s`)
  - `POST /api/show` — model metadata inspection (`parameter_size: 9.0B`, `quantization_level: Q4_K_M`, `capabilities: ["completion", "vision", "tools", "thinking"]`, `declared_context_length: 262144`)
  - `POST /api/chat` — NDJSON streaming inference (`stream: true`, `think: bool`, `keep_alive`, `options: { num_ctx, temperature }`, `messages`, optional `tools`; `DEFAULT_CHAT_TIMEOUT_SEC = 60.0s`, overridable via `NOVA_OLLAMA_CHAT_TIMEOUT_SEC`)
- **Thinking vs Normal Mode Behavior:** Verified against local `qwen3.5:9b` (`6,550,825,550` bytes):
  - `think: false` emits direct `message.content` tokens with minimal latency.
  - `think: true` emits `message.thinking` chunks with empty `message.content` first; `OllamaProvider.stream_chat` maps these to `StreamChunk(delta="", phase="reasoning")` so UI indicators can animate without leaking raw chain-of-thought into stored or displayed message text.

---

## 9. Real Model Inference Evidence

1. **Direct Baseline Probe (`qwen3.5:9b`, `stream: true`, `num_ctx: 4096`):**
   - `think: false` produced direct `message.content` (`load_duration: 10,882,531,700 ns` (~`10.88s`) on cold model load; `~42ms` generation for 2 tokens when warm).
   - `think: true` produced `message.thinking` chunks prior to final `message.content`, verifying thinking-trace boundary.
2. **Python Live Integration (`test_real_qwen_streaming_and_thinking_separation`):**
   - Sent `"Reply with the exact word NOVA_M2_OK and nothing else."` (`thinking_enabled: false`), received real `"NOVA_M2_OK"` completion event with token counts, closed SQLCipher DB, reopened, verified persisted assistant message (`detail.model == "qwen3.5:9b"`).
   - Executed `models.inspect` confirming `qwen3.5:9b` and `"thinking"` capability.
   - Sent `"What is 17 + 25? Reply with just the number 42."` (`thinking_enabled: true`), observed `phase == "reasoning"` empty deltas followed by `"42"` in final content with `"Thinking Process"` absent.
3. **Rust ↔ Python ↔ Ollama Cross-Process Test (`m2_rust_python_ollama_streaming_persistence_and_cancel`):**
   - Sent `"Reply with the exact token NOVA_RUST_PY_OK."` through `Supervisor::call_ipc`, received streamed events via Rust `SupervisorSink`, verified persisted message across supervisor shutdown + restart (`conversation.get`).
4. **Live WebView2 Desktop App with Real `qwen3.5:9b`:**
   - **Turn 1 (`Normal Mode`):** Prompted for a 2-row GFM Markdown comparison table (`RAM` vs `VRAM`) and Python snippet; observed Orb transition `Idle → Thinking → Idle`, `Stop generation` visible mid-stream, and completed reply displaying rendered table & code block with metadata `72 prompt · 96 gen tokens · 14.46s`.
   - **Turn 2 (Multi-turn context):** Asked `"What were the two items compared in the table you just created? Reply in one short sentence."`; Qwen answered `"The table compared Random Access Memory (RAM) and Video RAM (VRAM)."` (`196 prompt · 17 gen tokens · 0.74s`), confirming multi-turn context assembly.
   - **Restart Persistence + Turn 4 (`Thinking: On`):** Closed `nova_desktop.exe` cleanly via `WM_CLOSE`, relaunched `scripts/dev.ps1` against the same DPAPI-protected `nova.db`, verified restored thread still contained `"Random Access Memory"`, then submitted `"What is 14 * 3? Reply with just the number."` with `Thinking: On`; observed `42` returned cleanly without raw reasoning chain leakage (`THINKING_MODE_HAS_42=True`, `THINKING_NO_RAW_CHAIN=True`).

---

## 10. Streaming and Cancellation Results

- **Python Unit Cancellation (`test_ipc_active_cancellation_and_busy_guard`):** Verified concurrent `conversation.submit` on the same conversation returns `CONVERSATION_BUSY`, and `conversation.cancel` aborts the stream mid-flight preserving partial content (`"First "`) with `status == "cancelled"`.
- **Rust ↔ Python Cancellation (`m2_rust_python_ollama_streaming_persistence_and_cancel`):** Submitted a long 500-word prompt, triggered `conversation.cancel` via Rust `Supervisor` immediately after `conversation.started` / first delta, confirmed `conversation.cancelled` event arrived cleanly and persisted status became `cancelled`, then restarted Python and reloaded history.
- **Live WebView2 UI Stop Button:** Submitted `"Write a detailed 500-word essay explaining operating system virtual memory and paging."` in `Thinking: On`, clicked `Stop generation` (`STOP_CLICKED=True`), observed `cancelled` badge (`CANCELLED_BADGE_VISIBLE=True`) and safe recovery back to `Idle` Orb state, which persisted across restart (`06_m2_restored_after_restart.png` showing `cancelled` + `"No content produced."`).

---

## 11. Tests and Exact Results

All automated checks below were executed cleanly **after the final code edit (`1700e32`)**:

### A. Python Intelligence Suite (`apps/intelligence\.venv\Scripts\pytest.exe tests -v`) — **29/29 PASS (`24.96s`)**
| Test Group / Case | Mode | Result | Notes |
|---|---|---|---|
| `tests/test_dispatcher.py` (7 tests) | Unit (Mock) | **PASS** | M1 handshake/version/health/echo/unknown/shutdown |
| `tests/test_ipc_parser.py` (7 tests) | Unit | **PASS** | NDJSON framing, malformed/oversized/extra fields/major version |
| `tests/test_ollama.py` (4 tests) | Unit (Mock) | **PASS** | `/api/tags` installed/missing/unreachable/malformed |
| `tests/test_server_and_logging.py` (3 tests) | Unit | **PASS** | Server loop (`stdout`/`stdin`), EOF exit, JSON `stderr` log redaction |
| `tests/test_storage_sqlcipher.py::test_dpapi_roundtrip_and_fail_closed_when_key_missing` | Real Win32 DPAPI + SQLCipher | **PASS** | Raw DB non-plaintext, wrong key rejected, missing key fails closed without data loss |
| `tests/test_storage_sqlcipher.py::test_sqlcipher_migrations_crud_fts5_backup_and_interrupted_recovery` | Real SQLCipher + FTS5 | **PASS** | Seed defaults, CRUD, FTS5 search, interrupted `incomplete` recovery, `sqlcipher_export` backup |
| `tests/test_ollama_chat_and_context.py::test_ollama_streaming_filters_thinking_and_preserves_content` | Unit (Mock HTTP) | **PASS** | `think: true` filtering and metadata parsing |
| `tests/test_ollama_chat_and_context.py::test_ollama_error_mappings` | Unit (Mock HTTP) | **PASS** | `MODEL_NOT_FOUND`, `OLLAMA_MALFORMED_RESPONSE`, `STREAM_INTERRUPTED`, `GENERATION_TIMEOUT`, `OLLAMA_UNREACHABLE` |
| `tests/test_ollama_chat_and_context.py::test_context_budget_trims_oldest_turns_and_ignores_failed_messages` | Unit | **PASS** | Token headroom, oldest turn trim, skipped failed messages |
| `tests/test_chat_service_and_cancellation.py::test_ipc_conversation_submit_stream_persist_and_settings` | IPC + Real SQLCipher + Mock Ollama | **PASS** | End-to-end dispatcher streaming + `settings.update` |
| `tests/test_chat_service_and_cancellation.py::test_ipc_active_cancellation_and_busy_guard` | IPC + Thread Cancel | **PASS** | `CONVERSATION_BUSY` + mid-stream `conversation.cancel` |
| `tests/test_chat_service_and_cancellation.py::test_real_qwen_streaming_and_thinking_separation` | **Real Ollama `qwen3.5:9b`** + SQLCipher | **PASS** | Real normal mode + `models.inspect` + real `thinking=True` separation |

### B. Frontend Suite (`apps/desktop`) — **PASS (`7.68s` total)**
| Check | Scope | Result | Notes |
|---|---|---|---|
| `pnpm typecheck` (`tsc --noEmit`) | All TS/TSX files | **PASS** | Zero TypeScript errors |
| `pnpm test` (`vitest run`) | `src/app/App.test.tsx` (`5` tests) | **PASS** | Restore + Markdown, stream + Orb `Thinking`/`Idle` + `Stop`, CRUD (`create`/draft, switch, rename, delete confirm, GFM table/code), Settings + M1 tabs (`Overview` echo/`Tasks`/`Memory`/`Skills`/`CompactPanel`), service/chat error + `Error` orb state |
| `pnpm build` (`tsc && vite build`) | Production bundle | **PASS** | Built in `446ms` (`index-DCHcZjsk.js` `588.07 kB` / `181.68 kB` gzip; Vite emitted advisory warning for chunk > 500 kB) |

### C. Rust Host & Cross-Process Suite (`apps/desktop/src-tauri`) — **PASS (`20.32s` tests)**
| Check | Scope | Result | Notes |
|---|---|---|---|
| `cargo fmt --check` | Workspace Rust formatting | **PASS** | Exit 0 |
| `cargo clippy --all-targets -- -D warnings` | Host + integration tests | **PASS** | Zero warnings |
| Unit tests (`src/lib.rs`) | `2` IPC parsing tests | **PASS** | `2 passed` (`0.00s`) |
| `supervisor_integration.rs::python_sidecar_handshake_echo_health_and_clean_shutdown` | Real Rust ↔ Python | **PASS** | Handshake v1.1, echo, health, clean exit |
| `supervisor_integration.rs::ipc_sequential_invalid_unavailable_timeout_and_ollama_degraded` | Real Rust ↔ Python | **PASS** | Degraded offline Ollama, invalid params, timeout |
| `supervisor_integration.rs::python_unexpected_crash_triggers_bounded_restart_and_halt` | Real Rust ↔ Python | **PASS** | Bounded 3-restart halt |
| `supervisor_integration.rs::m2_rust_python_ollama_streaming_persistence_and_cancel` | **Real Rust ↔ Python ↔ `qwen3.5:9b`** + SQLCipher | **PASS** | Progressive stream, real cancel, restart persistence reload |

### D. Release Build & Live End-to-End Desktop Verification
| Check | Scope | Result | Notes |
|---|---|---|---|
| `pnpm tauri build --no-bundle` | Release EXE compilation | **PASS** | Built `nova_desktop.exe` in `25.31s` (`vite build` in `300ms`) |
| Release binary smoke test (`nova_desktop.exe`) | Launch + window render + `WM_CLOSE` | **PASS** | `RELEASE_WINDOW_FOUND=True`, `RELEASE_PY_AFTER_CLOSE=0` |
| Live WebView2 E2E (`verify_live_m2_part1.ps1` + `part2.ps1`) | Live Tauri dev UI + real `qwen3.5:9b` + DPAPI DB | **PASS** | Streaming Markdown table, multi-turn RAM/VRAM memory, `Stop generation`, restart restore, `Thinking: On`, `Settings` inspect, Compact Orb Panel, clean `WM_CLOSE` (`PY_AFTER_CLOSE=0`), non-plaintext `nova.db` (`69,632` B) + `nova.key.dpapi` (`312` B) |
| Physical Desktop Hotkey / Tray Context Menu | Default desktop hardware input | **NOT TESTED** | Automated verification runs inside the isolated agent desktop where Explorer tray right-click and physical keyboard injection differ from interactive Default desktop (carried forward from M1) |

---

## 12. Actual UI Screenshots

Six live WebView2 screenshots were captured during real `qwen3.5:9b` execution and inspected visually (stored outside Git in conversation scratch `screenshots_m2/`):

1. `01_m2_chat_empty.png` — Initial M2 dark Chat interface (`qwen3.5:9b`, `local ready`, `Normal Mode`, `Orb: Idle`, `Live Orb Mapping` legend).
2. `02_m2_qwen_markdown_reply.png` — Real streamed `qwen3.5:9b` response rendering a GFM Markdown table and fenced Python code block (`72 prompt · 96 gen tokens · 14.46s`), after Orb `Thinking → Idle` transition.
3. `03_m2_cancelled_and_history.png` — Multi-turn follow-up (`196 prompt · 17 gen tokens · 0.74s`) plus cancelled third request (`Thinking: On`, `Stop generation` clicked mid-stream, `cancelled` badge).
4. `04_m2_settings.png` — Settings panel showing live `Test Connectivity` inspection (`qwen3.5:9b installed`, `9.0B`, `Q4_K_M`, `completion, vision, tools, thinking`, `262144` max context) and configuration form.
5. `05_m2_compact_chat.png` — Compact Orb Panel showing `NOVA ready`, `qwen3.5:9b`, `Orb: Idle`, quick input, `Dashboard` button, and latest Qwen `Thinking: On` response (`42`).
6. `06_m2_restored_after_restart.png` — Reopened desktop window after full shutdown & relaunch restoring the 6-message encrypted SQLCipher conversation (`Give a 2-row markdown table...`), showing both the completed RAM/VRAM turn and `cancelled` (`No content produced.`) turn cleanly.

---

## 13. Performance Measurements

- **Direct Ollama `qwen3.5:9b` cold load (`num_ctx: 4096`):** `10.88s` (`load_duration: 10,882,531,700 ns`); warm 2-token generation: `~42ms`.
- **Live WebView2 Turn 1 (Normal Mode, Markdown table + code):** Model reported `14.46s` (`72` prompt / `96` completion tokens); UI wall time `16.68s`.
- **Live WebView2 Turn 2 (Warm context follow-up):** Model reported `0.74s` (`196` prompt / `17` completion tokens).
- **Test & Build Timings (post-final edit):**
  - `pytest` (29 tests incl. real Qwen normal + thinking): `24.96s`
  - `vitest` (5 tests) + `tsc` + `vite build`: `7.68s` total (`vite build`: `446ms`)
  - `cargo test` (2 unit + 4 cross-process integration incl. real Qwen + restart): `20.32s`
  - `pnpm tauri build --no-bundle` (release build): `25.31s`
- **Production Bundle Sizes:** `dist/assets/index-DCHcZjsk.js` `588.07 kB` (`181.68 kB` gzip), `dist/assets/index-DQdhQPWU.css` `39.83 kB` (`6.98 kB` gzip).

---

## 14. Known Issues & Limitations

1. **Vite Chunk Size Advisory:** Including `react-markdown` + `remark-gfm` expanded the main JS chunk to `588.07 kB` minified (`181.68 kB` gzip), emitting a non-fatal Vite >500 kB chunk warning during production builds. Code-splitting `ChatPanel` / `MarkdownContent` or configuring Rolldown manual chunks can resolve this cleanly in a later pass.
2. **React 19 `StrictMode` Remount Behavior (Fixed & Verified):** Initial testing revealed that resetting `loadedOnceRef` in `useEffect` cleanup (together with isolating `searchQuery` via `searchQueryRef`) was required so double-invoked effects in development mode reliably restore history after restart.
3. **Simulated/Future Orb States:** `Listening`, `Working`, and `Speaking` have no live voice/action subsystems in M2 and remain labeled `Future M3/M4` in the UI mapping legend rather than simulating voice input.
4. **Offline Search Scope:** `conversation.list(search=...)` uses SQLite FTS5 phrase matching over message content plus `LIKE` over conversation titles; advanced semantic embeddings and Context Capsules are deferred to M5.

---

## 15. Git Commits (M1 Preserved + M2 Additions on `main`)

- *Preserved M1 Baseline:* `08302e4` → `2fad4dc` (6 commits untouched)
- `05da338` — `feat(contracts): extend IPC v1.1 contracts for streaming chat and settings`
- `dc9759f` — `feat(storage): add SQLCipher and DPAPI encrypted conversation storage`
- `2584cd9` — `feat(models,chat): implement Ollama streaming adapter, context budget, and cancellation`
- `cd7f586` — `feat(host): extend Rust IPC and Tauri commands for M2 streaming chat`
- `bd15a75` — `feat(ui): implement streaming chat interface, markdown rendering, and settings`
- `1700e32` — `fix(ui): fix StrictMode history restore, compact fallback, and add CRUD tests`
- *(Current commit)* — `docs(m2): add M2 implementation report and update README`

---

## 16. Cost Confirmation

**Total additional financial expenditure for M2: ₹0.**  
All libraries added (`sqlcipher3`, `react-markdown`, `remark-gfm`) are free open-source dependencies, all inference runs locally via Ollama against the pre-existing `qwen3.5:9b` weights (`Q4_K_M`), cloud providers remain disabled, and no external APIs, subscriptions, or plugins were purchased or installed.

---

## 17. Remaining Work for M3

M3 builds supervised desktop operator capabilities on top of M2's conversational engine and `ChatRequest.tools` / `ChatMessage.tool_calls` compatibility layer:

1. **Tool Registry & Typed Action Schemas:** Define explicit, sandboxed local action tools with strict argument validation (no arbitrary shell access from React).
2. **Permission & Confirmation Gateways:** Interactive user confirmation flows and Orb `Working` state transitions before executing desktop actions.
3. **Tasks & Action Audit Trail:** Implement the `Tasks` dashboard tab backed by encrypted execution logs in SQLCipher.
4. **Code Splitting Optimization (Optional Cleanup):** Lazy-load Markdown renderer chunks to eliminate the Vite 500 kB chunk advisory.
