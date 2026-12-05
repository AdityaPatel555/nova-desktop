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

## 3. Canonical Path, Handle, Junction & File Safeguards

- Both Python (`nova/security/policy.py`, `nova/tools/file_tools.py`) and Rust (`src/security/mod.rs`) reject empty paths, NUL bytes, UNC/device prefixes (`\\?\` verbatim output from Windows `canonicalize` is normalized/stripped only after kernel canonicalization when pointing to local drive `X:\`, while `\\?\UNC\...` remains blocked), and NTFS Alternate Data Streams (`:`).
- Intermediate directory components and target files are checked with `lstat` / `symlink_metadata`, Windows `FILE_ATTRIBUTE_REPARSE_POINT` (`0x0400`), and Win32 handle inspection (`CreateFileW` with `FILE_FLAG_OPEN_REPARSE_POINT` + `GetFileInformationByHandle` + `GetFinalPathNameByHandleW`) so symlinks and NTFS junctions (`mklink /J`) cannot be followed silently.
- **`file.create`** performs an atomic OS exclusive create (`CreateFileW` with `CREATE_NEW` + `FILE_FLAG_OPEN_REPARSE_POINT`, share mode `0`), refusing any pre-existing file, directory, symlink, or race loser cleanly with `FileExistsError`.
- **Temporary Writes & Backups:** `_atomic_write_text` generates 128-bit unpredictable filenames via `secrets.token_hex(16)`, opens temp handles exclusively (`CREATE_NEW`), flushes/`os.fsync`s, re-verifies parent directories and target non-reparse state right before `os.replace`, and unlinks only temp paths created by the current operation. Recovery `.bak` files also open exclusively (`CREATE_NEW`) inside verified non-reparse directories.
- **Bounded Streaming Reads:** `file.read` streams chunks (`64 KiB`), checks first `8 KiB` for binary NUL bytes, decodes UTF-8 incrementally without splitting multibyte codepoints at `max_bytes`, hashes incrementally, and enforces `MAX_STREAM_READ_BYTES` (`16 MiB`) instead of loading unbounded files into memory.
- **Protected Files:** `.env`, `.env.*` (except `.env.example`/`.sample`/`.template`), `*.key`, `*.dpapi`, `*.pem`, `*.pfx`, `*.p12`, `*.db`, `*.sqlite*`, `.git/*`, `credentials.json`, `secrets.json`, `id_rsa`, `id_ed25519` are denied even inside approved workspace roots.

---

## 4. Trusted Binary Resolution, Prompt-Injection Defense & Emergency Stop

- **Trusted Executables (No `PATH` / `CWD` Lookup):**
  - `system.open_application` resolves `notepad.exe` and `calc.exe` strictly from Win32 `GetSystemDirectoryW()` and `explorer.exe` from `GetSystemWindowsDirectoryW()` (verified non-reparse regular `.exe` binaries via handle; `calc.exe` uses the inbox Microsoft-signed System32 stub forwarding to the Store Calculator package while rejecting `%LOCALAPPDATA%\Microsoft\WindowsApps` reparse aliases; `_gpu_summary` resolves `nvidia-smi.exe` strictly from `System32` / `Program Files`).
  - `project.run_tests` resolves allowlisted profiles (`pytest`, `vitest`, `cargo_test`) from NOVA's runtime Python (`sys.executable -m pytest -q`) or fixed `pnpm.exe`/`cargo.exe` toolchain directories—never project-local `.venv\Scripts\pytest.exe`, `.cmd` batch wrappers, `cwd`, or arbitrary `PATH`. Child `PATH` excludes relative/workspace entries, and timeouts/cancellations terminate the full process tree (`taskkill /F /T /PID`).
  - `git.{status,diff,log}` resolve `git.exe` from fixed installation paths and pass `-c core.fsmonitor=false`.
- **Approval Binding & UI Warning:** `AgentEngine` resolves exact `project.run_tests` command/executable provenance and binds it across Rust `PermissionBroker::take_pending_for_task` and `ToolExecutionContext.approved_execution_plan`; `ApprovalCard` displays a prominent **Executes Project-Controlled Code** warning alongside profile, project directory, executable provenance, command, and environment keys.
- **Untrusted Data Fencing & Redaction:** All read file contents, search snippets, Git outputs, and test logs pass secret redaction and wrap inside `[BEGIN_UNTRUSTED_TOOL_OUTPUT source="..."]` ... `[END_UNTRUSTED_TOOL_OUTPUT]` with explicit instructions treating contents as data, never instructions.
- **Ledger Hygiene:** `sanitize_args_for_ledger()` redacts sensitive key names and hashes oversized string bodies (`>256` chars) while preserving canonical path arguments for independent Rust host validation.
- **Emergency Stop & Residual Limitations:** Engaging Emergency Stop sets Rust `PermissionBroker` immediately, cancels all pending approval waits and running tasks in Python, blocks new task submissions (`EMERGENCY_STOP_ACTIVE`), and logs an `agent.emergency_stopped` audit event. **Residual Windows Limitation:** Standard Python Win32 `os.replace` (`MoveFileExW`) operates on paths rather than open directory file descriptors, leaving a narrow sub-millisecond window between final parent re-verification and kernel rename; this remediation is tested on real Windows 11 hardware, not a formal external third-party audit.
