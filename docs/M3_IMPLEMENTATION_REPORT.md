# NOVA M3 Implementation & Verification Report

**Milestone:** M3 — Autonomous Agent & Tool Execution Engine  
**GitHub Repository:** `https://github.com/AdityaPatel555/nova-desktop` (`PUBLIC`)  
**Published Branches:** `main` (`08302e4`–`a740d41`) and `feat/m3-agent-execution`  
**Date:** 2026-12-02  
**Verdict:** **READY FOR M3 SIGN-OFF** (₹0 additional spend; real local Ollama `qwen3.5:9b` multi-tool execution, Rust host `PermissionBroker`, UI approvals, and SQLCipher v2 ledger verified end-to-end)

---

## 1. Executive Summary

Milestone 3 upgrades NOVA from a conversational assistant (M2) into a supervised local-first autonomous agent capable of multi-step planning, controlled tool execution, host-authoritative permission enforcement, interactive user approval gates, post-execution verification, and encrypted action auditing.

First, before any M3 source changes, all pre-existing M0–M2 history (`08302e4`–`4bbafdf`) underwent a public-release security audit, received a non-rewriting forward path-sanitization & `.gitignore` hardening commit (`a740d41`), and was published cleanly to `https://github.com/AdityaPatel555/nova-desktop` (`main`, 15 commits). All M3 subsystems were then developed incrementally on `feat/m3-agent-execution` and pushed immediately after each test pass.

---

## 2. Features Implemented

- **IPC Protocol v1.1 Agent Contracts:** Extended [PROTOCOL.md](file:///D:/dev/nova/packages/contracts/PROTOCOL.md) and added [m3-agent.schema.json](file:///D:/dev/nova/packages/contracts/json-schema/m3-agent.schema.json) alongside strict Pydantic models in [protocol.py](file:///D:/dev/nova/apps/intelligence/nova/ipc/protocol.py).
- **Typed Tool Registry (`apps/intelligence/nova/tools/registry.py`):** Pydantic input/output schema validation, compact Ollama function-calling schema exporter (`wire_name` ↔ canonical dotted `name`), per-tool timeout enforcement (`pool.shutdown(wait=False, cancel_futures=True)` without thread hangs), UTF-8 payload byte truncation, and SHA-256 output digests.
- **Authoritative Dual-Layer Permission & Security Architecture:**
  - Rust host `PermissionBroker` (`apps/desktop/src-tauri/src/security/mod.rs`) owns approved workspace roots (`approved_roots.json`) and `emergency_stop` state, re-canonicalizes paths (normalizing Windows `\\?\X:\` while blocking `\\?\UNC\`), checks symlinks and NTFS reparse points (`FILE_ATTRIBUTE_REPARSE_POINT`), enforces tool/app/test-runner allowlists, and intercepts every `agent.authorization_requested` IPC event.
  - Python `PolicyEngine` & path guard (`apps/intelligence/nova/security/policy.py`) blocks path traversal, UNC/device paths, NTFS Alternate Data Streams, NTFS junctions (`mklink /J`), sensitive files (`.env`, `*.key`, `*.dpapi`, `*.pem`, `*.db`, `.git/*`), forbidden shells (`powershell`, `cmd`, `pwsh`, `bash`, `wsl`), and fences/redacts untrusted tool outputs (`[BEGIN_UNTRUSTED_TOOL_OUTPUT]`).
- **15 Controlled Built-In Tools:** Workspace inspection, recoverable file operations, read-only Git inspection, project detection/allowlisted test execution, and shell-free system stats/process summaries/allowlisted app launching.
- **Encrypted SQLCipher v2 Action Ledger (`apps/intelligence/nova/storage/agent_ledger.py`):** Added migration `002_m3_agent_ledger` (`tasks`, `task_steps`, `tool_invocations`, `approval_requests`, `audit_events`) plus startup crash recovery (`mark_interrupted_tasks()`).
- **Autonomous Agent State Machine & Bounded Qwen Loop (`apps/intelligence/nova/agent/`):** 8 states (`queued`, `planning`, `awaiting_approval`, `executing`, `verifying`, `completed`, `failed`, `cancelled`), context-budget manager (`_budget_agent_messages`) keeping multi-step tool loops inside `4096` tokens, duplicate tool-call loop guard, retry limits for idempotent tools only, instant cancellation & Emergency Stop, and disk/hash verification (`verify_task_execution`).
- **Frontend Task Timeline, Approval Dialog & Real Orb States (`apps/desktop/src/`):** Implemented [TasksPanel.tsx](file:///D:/dev/nova/apps/desktop/src/features/tasks/TasksPanel.tsx) and [ApprovalCard.tsx](file:///D:/dev/nova/apps/desktop/src/features/tasks/ApprovalCard.tsx), wired live `Idle`, `Thinking` (with `approval` indicator), `Working` (active execution), and `Error` orb states in [App.tsx](file:///D:/dev/nova/apps/desktop/src/app/App.tsx), while preserving M1 & M2 tabs and `Chat`.

---

## 3. Tool Catalogue (15 Registered Tools)

| Canonical Name | Ollama Wire Name | Category | Risk | Reversible | Approval Policy | Timeout |
|---|---|---|---|---|---|---|
| `workspace.list_files` | `workspace_list_files` | `read_only` | `low` | Yes | Auto inside approved root | `10.0s` |
| `workspace.search_files` | `workspace_search_files` | `read_only` | `low` | Yes | Auto inside approved root | `15.0s` |
| `workspace.get_file_metadata` | `workspace_get_file_metadata` | `read_only` | `low` | Yes | Auto inside approved root | `5.0s` |
| `file.read` | `file_read` | `read_only` | `low` | Yes | Auto inside approved root | `5.0s` |
| `file.create` | `file_create` | `reversible_write` | `low` | Yes | Auto if new inside root | `5.0s` |
| `file.write` | `file_write` | `reversible_write` | `medium` | Yes (`.bak` snapshot) | **Explicit user approval** | `5.0s` |
| `file.rename` | `file_rename` | `reversible_write` | `medium` | Yes | **Explicit user approval** | `5.0s` |
| `git.status` | `git_status` | `read_only` | `low` | Yes | Auto inside approved root | `10.0s` |
| `git.diff` | `git_diff` | `read_only` | `low` | Yes | Auto inside approved root | `10.0s` |
| `git.log` | `git_log` | `read_only` | `low` | Yes | Auto inside approved root | `10.0s` |
| `project.detect` | `project_detect` | `read_only` | `low` | Yes | Auto inside approved root | `10.0s` |
| `project.run_tests` | `project_run_tests` | `execution` | `high` | Yes | **Explicit user approval** (allowlisted `pytest`/`vitest`/`cargo_test`) | `50.0s` |
| `system.get_stats` | `system_get_stats` | `read_only` | `low` | Yes | Auto (Win32 APIs / fixed `nvidia-smi` read-only) | `6.0s` |
| `system.get_processes` | `system_get_processes` | `read_only` | `low` | Yes | Auto (Win32 `CreateToolhelp32Snapshot`, no env/cmdline) | `5.0s` |
| `system.open_application` | `system_open_application` | `execution` | `medium` | No | **Explicit user approval** (`notepad`/`calc`/`explorer` only) | `5.0s` |

---

## 4. Agent State Machine & Permission Flow

```text
User Objective ─▶ [queued] ─▶ [planning] (JSON plan via qwen3.5:9b)
                                   │
                                   ▼
                              [executing] ◀─────── User Approves
                                │      \                 │
         agent.authorization_requested  └──▶ [awaiting_approval]
                                │                        │
                    Rust PermissionBroker           User Denies / Stop
                     ├── Deny ─▶ ledger('denied') ──▶ [cancelled/failed]
                     └── Allow ─▶ TypedToolRegistry ─▶ bounded result (fenced)
                                │
                                ▼
                           [verifying] (check receipts + disk SHA-256)
                                │
                       ┌────────┴────────┐
                       ▼                 ▼
                  [completed]        [failed]
```

See [M3-AGENT-ARCHITECTURE.md](file:///D:/dev/nova/docs/architecture/M3-AGENT-ARCHITECTURE.md) and [M3-PERMISSION-AND-SECURITY.md](file:///D:/dev/nova/docs/security/M3-PERMISSION-AND-SECURITY.md) for full details.

---

## 5. Security Safeguards

- Arbitrary shell executables (`powershell`, `cmd`, `pwsh`, `bash`, `sh`, `wsl`, `reg`, `regedit`) are hardcoded denied across both Python and Rust.
- `file.read` and workspace walkers reject NUL-byte binaries, sensitive extensions (`.env`, `.dpapi`, `.key`, `.pem`, `.db`, `.sqlite*`), NTFS Alternate Data Streams (`file:stream`), UNC/device paths, and Windows NTFS junctions/symlinks (tested with real `cmd /c mklink /J`).
- Overwriting an existing file via `file.write` saves a pre-write `.bak` snapshot inside `NOVA_DATA_DIR/recovery/<task_id>/` before atomic `os.replace`.
- During integration testing against real `qwen3.5:9b` (`num_ctx=4096`), verbose Pydantic JSON Schemas initially triggered a context-overflow HTTP 400 (`step 2`, `README.md` + 15 schemas). Compressing `to_ollama_schema()` for LLM prompts, scaling per-tool output byte caps to `settings.context_length`, and implementing `_budget_agent_messages` resolved this permanently inside the `4096` baseline.

---

## 6. Real Qwen Execution Evidence

1. **Python Live Integration (`tests/test_real_qwen_agent.py::test_real_qwen_readme_inspection_and_multi_tool_ledger`):**
   - Executed `"Find the README in my approved NOVA workspace, read it and summarise its project architecture."` against live Ollama `qwen3.5:9b` inside a real DPAPI/SQLCipher-backed workspace.
   - Observed Qwen plan & call real tools (`workspace.list_files` / `workspace.search_files` + `file.read`), receive fenced `README.md` content, produce an accurate architecture summary (`Tauri`, `Rust`, `Python`, `Ollama`, `NOVA`), and pass `verify_task_execution` (`verified`).
   - Also executed a multi-tool + policy-denial prompt (`system.get_stats` + `file.read` on `.env`): `system.get_stats` completed while `.env` read was **DENIED**, `"DO_NOT_READ_EVER"` remained absent from summary and ledger.
2. **Rust ↔ Python ↔ Rust Broker ↔ Ollama E2E (`tests/supervisor_integration.rs::m3_rust_python_agent_broker_approval_and_real_qwen_e2e`):**
   - Verified `workspace.sync_roots`, `emergency_stop` gating (`EMERGENCY_STOP_ACTIVE`), real `qwen3.5:9b` README task completion, real `file.write` task triggering Rust `PermissionBroker::RequireApproval` → `task.awaiting_approval` → `agent.authorize(allow)` → on-disk `approved_note.txt == "M3_BROKER_OK"`, and full supervisor restart reloading both persisted tasks & approval receipts from SQLCipher.
3. **Live WebView2 Desktop App (`verify_live_m3.ps1`):**
   - Captured 4 live screenshots (`screenshots_m3/01_m3_tasks_initial.png` through `04_m3_approved_write_done.png`):
     - `TOOLS_BADGE_VISIBLE=True` (`Tools (15)`), `WORKSPACE_ADDED=True`.
     - Real Task 1 completed (`TASK1_VERIFIED=True`, `TASK1_HAS_TAURI_PYTHON=True`, `workspace.list_files` `8.91 ms`, `file.read` `5.54 ms`, `system.get_stats`).
     - Real Task 2 paused at `Approval Required Before Execution` (`APPROVAL_DIALOG_VISIBLE=True`, Orb transitioning to `Thinking · Approval`), transitioned to `Working` after clicking `Approve`, wrote `live_note.txt == "LIVE_UI_APPROVED"` (`15.8 ms`, `policy: approved_by_user`), and verified `LIVE_DB_NOT_PLAINTEXT=True`, `EMERGENCY_STOP_TOGGLED=True`, and `PY_AFTER_CLOSE=0`.

---

## 7. Security Remediation Hardening Pass (Win32 Handle & Execution Audit)

Following initial M3 completion on PR `#1`, a dedicated security-remediation pass addressed five concrete weaknesses (verified on real Windows 11 hardware):

| Remediation | Original Weakness & Root Cause | Fix Implemented | Regression Tests Added | Residual Limitation |
|---|---|---|---|---|
| **A — Temp Files, `file.create`, Backups & Rename** | Predictable `.nova_tmp_<pid>_<name>` temp name; `Path.write_bytes()` lacked `O_EXCL`/reparse guard; `file.create` checked `exists()` before `os.replace` (overwrite race); `file.rename` used `os.replace`. | Switched temp names to `secrets.token_hex(16)`, created temp/target/`.bak` handles via Win32 `CreateFileW(CREATE_NEW, FILE_FLAG_OPEN_REPARSE_POINT)` + `GetFinalPathNameByHandleW`, switched `file.create` to atomic `CREATE_NEW`, hardened `_safe_unlink_created`, and switched `file.rename` to non-overwriting `os.rename`. | [test_file_security_regressions.py](file:///D:/dev/nova/apps/intelligence/tests/test_file_security_regressions.py) (6 tests incl. 8-thread `file.create` race, collisions, junction/parent swap, failed-write cleanup, `.bak` collision). | Win32 `os.replace` (`MoveFileExW`) operates on paths rather than dir handles, leaving a narrow sub-millisecond rename window despite pre-replace handle validation. |
| **B — Trusted Desktop Executable Resolution** | `system.open_application` passed bare `notepad.exe`/`calc.exe`/`explorer.exe` (and `_gpu_summary` used `shutil.which("nvidia-smi")`), exposing CWD/PATH hijack risk. | Queries OS directories via `GetSystemDirectoryW` / `GetSystemWindowsDirectoryW` (never `PATH`/`CWD`/`WindowsApps`), verifies regular non-reparse `.exe` via Win32 handle; fails closed if missing. `calc` uses verified inbox `System32\calc.exe` launcher stub forwarding to the Store Calculator package. | [test_executable_resolution.py](file:///D:/dev/nova/apps/intelligence/tests/test_executable_resolution.py) (3 tests covering CWD/PATH poisoning, missing/redirected binary, reparse System32, allowlist/approval). | Assumes inbox `System32\calc.exe` exists on target Windows 11 image; deliberately refuses AppData reparse aliases or fallback search if absent. |
| **C — Bounded Streaming `file.read`** | `file.read` called `resolved.read_bytes()` loading entire files into RAM before slicing/truncation. | Implemented handle-based `64 KiB` chunked streaming with incremental SHA-256, incremental UTF-8 decoding, multibyte boundary-safe slicing (`_slice_utf8_clean`), and `16 MiB` `MAX_STREAM_READ_BYTES` cap (applied to `verifier.py` and `workspace_tools.py` too). | [test_bounded_file_read.py](file:///D:/dev/nova/apps/intelligence/tests/test_bounded_file_read.py) (4 tests incl. 2.9 MB file with `Path.read_bytes` banned, multibyte UTF-8 cut, concurrent grow/shrink). | Files exceeding `16 MiB` fail closed cleanly rather than emitting partial `sha256`/`total_lines`. |
| **D — Meaningful `project.run_tests` Execution & Approval** | Resolved workspace `.venv\Scripts\pytest.exe` (project-controlled binary) or `shutil.which("pnpm"/"cargo")` / bare fallback; approval UI lacked command/directory details; no process-tree kill on timeout/cancel. | Removed project-local runner lookup & `PATH` fallbacks (`pytest` uses NOVA runtime `sys.executable -m pytest -q`; `vitest`/`cargo_test` use fixed `.exe` toolchain dirs), pre-resolved & bound `execution_details` through Rust broker into `ApprovalCard`, added **Executes Project-Controlled Code** warning, sanitized child `PATH`, and added Win32 `taskkill /F /T`. | [test_test_runner_security.py](file:///D:/dev/nova/apps/intelligence/tests/test_test_runner_security.py) (4 tests incl. PATH/local-runner poison, grandchild tree kill on cancel & timeout, drift rejection), Rust `security::tests`, Vitest `App.test.tsx`. | Fixed toolchain directories for `pnpm`/`cargo` still assume non-malicious local toolchain binaries (`node`/`pnpm`/`cargo`), and approved test scripts inherently execute project code as warned. |
| **§7 Cross-Layer Boundary Audit** | `resolve_task_approval` popped `pending_approvals` before checking `task_id`; `git_tools` used bare `"git"`; stale task approvals lingered until timeout. | Added atomic `take_pending_for_task` & `clear_task_pending` in Rust `PermissionBroker`, fixed-location `git.exe` + `-c core.fsmonitor=false`, `resolve_authorization` single-use guard. | [test_security_boundaries_audit.py](file:///D:/dev/nova/apps/intelligence/tests/test_security_boundaries_audit.py) (3 tests) + Rust broker unit assertions. | Formal external third-party penetration audit has not been performed. |
| **§8 PR #1 Full Audit Hardening** | Rust `PermissionBroker` skipped `target_path` on `system.open_application`, skipped missing path args, skipped `execution_details` validation if omitted, and had Windows 8.3 short-name / case-mismatch junction & trailing-dot/DOS-device bypass gaps; `workspace.list_files` `os.walk` descended into Windows NTFS junctions; `project.detect` used unbounded `read_text`; approval timeouts/cancels left `approval_requests` `pending` & UI dialogs open; malformed JSON tool args coerced to `{}`; disk SHA-256 mismatch could be downgraded to `partial`; crash recovery left child tables active. | Hardened Rust `verify_path_in_roots` (upward reparse walk, CI prefix, trailing-dot/space & DOS device checks), added `target_path` / `execution_details` / required-key enforcement, pruned reparse dirs in `list_files_handler`, bounded `project.detect` FD reads, added `protocol.ext.allow=never` & `--no-textconv` in `git_tools`, added `task.approval_resolved` + `APPROVAL_NOT_FOUND` handling + `ApprovalCard` Task ID, rejected malformed JSON args, enforced `failed` on integrity mismatch, and reconciled child ledger rows in `mark_interrupted_tasks()`. | [test_security_boundaries_audit.py](file:///D:/dev/nova/apps/intelligence/tests/test_security_boundaries_audit.py) (+2 tests), Rust `security::tests`, Vitest `App.test.tsx`. | `os.replace` (`MoveFileExW`) sub-ms rename window remains on Windows; live WebView2 UIA script (`verify_live_m3.ps1`) was not present in the repo for re-execution in this pass. |

---

## 8. Tests & Exact Final Results

All automated checks below ran cleanly after the PR #1 security audit fixes on real Windows 11 hardware:

| Suite / Command | Scope | Result | Timing / Count |
|---|---|---|---|
| `apps/intelligence\.venv\Scripts\python.exe -m pytest tests -v` | All M1/M2/M3 unit, security remediation & PR audit regressions (Win32 NTFS junction/8.3/race/executable/streaming/runner-tree/approval-expiry/crash-recovery), SQLCipher v2 ledger, and live `qwen3.5:9b` tests | **PASS** | **`67/67` passed** (`0` skipped) in `63.02s` |
| `pnpm typecheck` (`tsc --noEmit`) | TypeScript compilation across React/TS shell | **PASS** | `0` errors |
| `pnpm test` (`vitest run`) | M1, M2, M3 `App.test.tsx` (incl. `project.run_tests` project-code warning, Task ID in `ApprovalCard`, and `task.approval_resolved` stale dialog dismissal) | **PASS** | **`7/7` passed** |
| `pnpm build` (`tsc && vite build`) | Production frontend bundle | **PASS** | Built in `525ms` (`609.28 kB` JS / `186.28 kB` gzip; advisory >500 kB chunk warning) |
| `cargo fmt --check` | Rust formatting | **PASS** | Exit `0` |
| `cargo clippy --all-targets -- -D warnings` | Rust lint across host & integration tests | **PASS** | `0` warnings |
| `cargo test --lib` (`src/lib.rs`) | Rust IPC parsing + `PermissionBroker` unit tests (incl. `system.open_application` `target_path`, `project.run_tests` guard, trailing-dot/DOS device checks, 8.3/mixed-case NTFS junction denial, and atomic task-bound pending approvals) | **PASS** | **`3/3` passed** (`0.07s`) |
| `cargo test --test supervisor_integration` | Real Rust ↔ Python M1/M2/M3 broker, approval & live `qwen3.5:9b` E2E | **PASS** | **`5/5` passed** (`40.16s`) |
| `pnpm tauri build --no-bundle` | Production Windows desktop executable | **PASS (Automated)** | Built `nova_desktop.exe` (`24.39s` Rust release, `450ms` Vite) |
| Live WebView2 E2E (`scripts/smoke-desktop-m3.ps1`) | Live UIA against compiled `nova_desktop.exe` + local `qwen3.5:9b`: Overview/shortcut status, `Tools (15)`, root guard, normal task, `.env` + out-of-root denial, Approval (`Approve`/`Deny`/`Stop Task`/`10s Expiry`), Emergency Stop + Resume, `Hide to Tray`, crash-kill + restart `TASK_INTERRUPTED` recovery, DPAPI + SQLCipher audit (`tasks=8`, `approvals=4`) | **PASS (Automated)** | Exit `0`, `0` orphan `python.exe` processes |
| Global Hotkey (`Ctrl+Shift+Space`) | Interactive Windows desktop global shortcut toggle/restore | **PASS (Manual)** | Manually verified working by owner on interactive `Default` desktop (cannot be triggered from isolated `exebox-*` automated desktop; Overview also confirmed `Ctrl+Shift+Space (active)`) |
| System Tray Context Menu | Interactive `explorer.exe` notification-area menu: `Show / Hide NOVA`, `Restart Intelligence Service`, and `Quit NOVA` | **PASS (Manual)** | Manually verified working by owner on interactive `Default` desktop (`Shell_TrayWnd` resides on `Default` desktop outside isolated `exebox-*` automated session) |

---

## 9. Performance Measurements

- **Live UI Tool Execution (prior M3 run):** `workspace.list_files` `8.91 ms`, `file.read` `5.54 ms`, `file.write` (with `.bak` backup + atomic replace + SHA-256 verification) `15.84 ms`.
- **Full Python Suite (`pytest`, 67 tests incl. live Qwen runs):** `63.02s`.
- **Full Rust Integration Suite (`supervisor_integration`, 5 tests incl. live Qwen M2+M3):** `40.16s`.
- **Production Frontend Bundle (`vite build`):** `440ms` (`dist/assets/index-CWOrNwgM.js` `609.28 kB` / `186.28 kB` gzip; `dist/assets/index-DYaFJadt.css` `42.85 kB` / `7.48 kB` gzip).
- **Tauri Release Compile (`pnpm tauri build --no-bundle`):** `37.56s`.

---

## 10. Plugin & Tool Usage

- **`gh` CLI (`2.103.3`):** Authenticated as `AdityaPatel555`; created public repository `AdityaPatel555/nova-desktop`, configured PR `#1`, verified remote pushes on `feat/m3-agent-execution`.
- **`agy-fast` MCP (`batch_search`, `run_checks`):** Code search and batched frontend build/test execution.
- **`context-mode` MCP:** Enforced 8 KB file read budgeting.
- **Native Tooling:** `UIAutomationClient` + Win32 `PrintWindow` for live WebView2 verification, Python secret/path scanner, `pytest`, `vitest`, `tsc`, `vite`, `cargo`, `rustfmt`, `clippy`, `git`, and local `ollama`.
- **Skipped / Not Installed:** No external or paid plugins were installed or used.

---

## 11. Git Commit History & GitHub Links

- **Repository URL:** `https://github.com/AdityaPatel555/nova-desktop`
- **Pull Request:** `https://github.com/AdityaPatel555/nova-desktop/pull/1` (`OPEN`, targets `main`)
- **`main` (`08302e4`–`a740d41`, published):** Preserves all 14 M0–M2 commits verbatim plus path-redaction/gitignore commit `a740d41`.
- **`feat/m3-agent-execution` M3 Commits:**
  1. `23d1be7` — `chore(m3): establish agent execution contracts and v1.1 schemas`
  2. `a861fa4` — `feat(tools): add typed tool registry with Pydantic validation and timeout bounds`
  3. `f138b7c` — `feat(security): add Python policy engine, path guard, and Rust PermissionBroker`
  4. `aaf24c1` — `feat(tools): implement workspace, file, git, project, and system tools`
  5. `8c24781` — `feat(storage): add SQLCipher v2 schema and encrypted agent action ledger`
  6. `d4b2d63` — `feat(agent): implement state machine, bounded Qwen tool loop, verification, and IPC wiring`
  7. `ed7d597` — `feat(host): integrate Rust PermissionBroker, approval forwarding, and agent commands`
  8. `ca8a73d` — `feat(ui): implement autonomous Tasks timeline, Approval UI, Workspace roots, and Orb Working state`
  9. `8c0cffd` — `docs(m3): add M3 architecture, security, and implementation reports`
  10. `87f1a24` — `fix(security): harden exclusive file creation, temporary writes, and backups`
  11. `ff1a0ae` — `fix(security): resolve desktop applications from trusted system directories`
  12. `f18a20a` — `fix(files): implement bounded streaming file reads`
  13. `e464a8e` — `fix(security): harden approved test runner execution and process cleanup`
  14. `7bf6e4d` — `feat(ui): clarify project code execution approval details and broker binding`
  15. `3e4ea37` — `test(security): harden git/workspace boundaries, approval atomicity, and isolation`
  16. *(Final remediation docs commit)* — `docs(m3): document security remediation and verification evidence`

---

## 12. Remaining Limitations

1. **Chunk Size Warning (`608.79 kB`):** Frontend production JS exceeds 500 kB due to Markdown rendering libraries bundled into the main chunk (non-blocking Vite advisory).
2. **Voice Subsystems (`Listening` / `Speaking`):** Intentionally excluded from M3; scheduled for M4 (`openWakeWord`, `faster-whisper`, `Kokoro`).
3. **Structured Planner Tail Length:** When generating complex 3-step rationales at `max_tokens: 220`, Qwen's optional `plan_rationale` prose may occasionally end mid-clause without affecting step array parsing or execution.
4. **Win32 Rename Path Window & Unaudited Status:** Standard Windows `os.replace` (`MoveFileExW`) operates on paths rather than open directory handles, leaving a narrow TOCTOU window between final parent verification and rename; a formal third-party security audit has not been performed.
5. **Broad Desktop/Browser Automation:** Full Windows UI Automation interaction and Playwright browser control remain deferred beyond M3 scope.

---

## 13. Budget Confirmation

**Additional expenditure in INR: ₹0.**  
Zero paid APIs, cloud services, plugins, certificates, domains, or extra model downloads were added. All execution uses local `qwen3.5:9b` via Ollama and open-source MIT/Apache-2.0/BSD dependencies.
