# NOVA M3 Security & Permission Architecture

**Scope:** Autonomous Agent & Tool Execution Engine (`feat/m3-agent-execution`)  
**Principle:** Model proposals are untrusted; Rust is the authoritative host Permission Broker; file contents and tool outputs are untrusted data.

---

## 1. Trust Boundaries

1. **React Frontend (`apps/desktop/src/`):** Untrusted UI layer. Zero shell, filesystem, or Ollama network capabilities (`capabilities/default.json` grants minimal window focus/visibility only). Sends typed requests only through Tauri commands.
2. **Rust Desktop Host (`apps/desktop/src-tauri/`):** Trusted host boundary (`PermissionBroker` in `src/security/mod.rs`). Owns persistent approved workspace roots (`%LOCALAPPDATA%\NOVA\data\approved_roots.json` or `NOVA_DATA_DIR/approved_roots.json`) and authoritative `emergency_stop` state.
3. **Python Intelligence Service (`apps/intelligence/`):** Executes registered tools only after local schema validation, canonical path checking, `PolicyEngine` evaluation, AND Rust `PermissionBroker` authorization (`agent.authorization_requested` → `agent.authorize`).
4. **Ollama / Qwen Model (`qwen3.5:9b`):** Can propose tool calls; cannot mutate workspace roots, bypass schema validation, grant permissions, or execute shell strings.

---

## 2. Permission Matrix

| Category | Examples | Default Decision | Enforced By |
|---|---|---|---|
| `read_only` (in approved root) | `workspace.list_files`, `workspace.search_files`, `workspace.get_file_metadata`, `file.read`, `git.status`, `git.diff`, `git.log`, `project.detect`, `system.get_stats`, `system.get_processes` | **Allow** + encrypted ledger receipt | Python `PolicyEngine` + Rust `PermissionBroker` |
| `reversible_write` (non-overwriting create) | `file.create` (fails if target exists) | **Allow** inside canonical root + SHA-256 verification | Python + Rust |
| `reversible_write` (overwrite / move) | `file.write` (saves recovery `.bak` first), `file.rename` | **Require User Approval** (`ApprovalCard`) | Rust `PermissionBroker` + `resolve_task_approval` |
| `execution` (strict allowlists only) | `project.run_tests` (`pytest`, `vitest`, `cargo_test`), `system.open_application` (`notepad`, `calc`, `explorer`) | **Require User Approval** | Allowlists + Rust `PermissionBroker` |
| Out-of-workspace, traversal, sensitive, or shell | `..\..`, `\\?\`, `\\server\share`, NTFS junction escapes, ADS `file:stream`, `.env`, `.dpapi`, `.key`, `.pem`, `.db`, `.git/`, `powershell`, `cmd`, `bash` | **Deny** immediately (no approval dialog shown) | Both Python + Rust independently |

---

## 3. Canonical Path, Junction & Sensitive File Safeguards

- Both Python (`nova/security/policy.py`) and Rust (`src/security/mod.rs`) reject empty paths, NUL bytes, UNC/device prefixes (`\\?\` verbatim output from Windows `canonicalize` is normalized/stripped only after kernel canonicalization when pointing to local drive `X:\`, while `\\?\UNC\...` remains blocked), and NTFS Alternate Data Streams (`:`).
- Intermediate directory components between canonical approved root and target are inspected with `lstat` / `symlink_metadata` for symlinks AND Windows `FILE_ATTRIBUTE_REPARSE_POINT` (`0x0400`) to block NTFS junction (`mklink /J`) escapes even inside the same drive.
- Protected files (`.env`, `.env.*` except `.env.example`/`.sample`/`.template`, `*.key`, `*.dpapi`, `*.pem`, `*.pfx`, `*.p12`, `*.db`, `*.sqlite*`, `.git/*`, `credentials.json`, `secrets.json`, `id_rsa`, `id_ed25519`) are blocked even inside approved workspace roots.

---

## 4. Prompt-Injection Defense, Redaction & Emergency Stop

- **Untrusted Data Fencing:** All read file contents, search snippets, Git outputs, and test logs are sanitized (control characters stripped, API key/bearer/token patterns redacted) and wrapped inside `[BEGIN_UNTRUSTED_TOOL_OUTPUT source="..."]` ... `[END_UNTRUSTED_TOOL_OUTPUT]` with explicit instructions treating contents as data, never instructions.
- **Ledger Hygiene:** `sanitize_args_for_ledger()` redacts sensitive key names and hashes oversized string bodies (`>256` chars) while preserving canonical path arguments for independent Rust host validation.
- **Recoverable Writes:** Overwriting an existing file via `file.write` snapshots pre-edit bytes to `NOVA_DATA_DIR/recovery/<task_id>/...bak` and verifies post-write SHA-256.
- **Emergency Stop:** Engaging Emergency Stop (`emergency_stop_agent`) sets Rust `PermissionBroker` immediately, cancels all pending approval waits and running tasks in Python, blocks new task submissions (`EMERGENCY_STOP_ACTIVE`), and logs an `agent.emergency_stopped` audit event.
