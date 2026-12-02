# NOVA — System Architecture

**Document version:** 0.1  
**Date:** 2 December 2026  
**Status:** Architecture baseline; M0 proof-of-concept work required  
**Architecture style:** Modular desktop host + supervised local intelligence service + replaceable providers/adapters

---

## 1. Architecture goals

The architecture must:

1. Run locally on Windows 11 without requiring paid services.
2. Keep the desktop UI responsive while model inference and automation run.
3. Separate trusted desktop/system operations from model reasoning.
4. Allow Python AI/automation components to evolve independently of the Rust host.
5. Keep the application provider-independent while starting with Ollama/Qwen.
6. Support local voice services and optional cloud adapters.
7. Make the Workspace Twin, Context Capsules and Skill Engine first-class domain systems.
8. Enforce permissions outside the LLM.
9. Support an open-source developer workflow and future OS adapters.

## 2. High-level architecture

```mermaid
flowchart TB
    U[User: voice / keyboard / orb] --> UI[React + TypeScript UI]
    UI <--> HOST[Tauri 2 / Rust Desktop Host]
    HOST <--> IPC[Versioned local IPC]
    IPC <--> PY[Python Intelligence Service]
    PY <--> ORCH[Agent Orchestrator]
    ORCH <--> ROUTER[Model Router]
    ROUTER <--> OLLAMA[Ollama / Qwen]
    ROUTER -. optional, disabled by default .-> CLOUD[Cloud Provider Adapters]
    ORCH <--> POLICY[Tool Registry + Policy Engine]
    POLICY <--> TOOLS[Built-in Tool Adapters]
    TOOLS <--> OS[Windows APIs / UIA / Playwright / Filesystem]
    PY <--> MEMORY[Encrypted SQLite / FTS]
    PY <--> TWIN[Digital Workspace Twin]
    PY <--> CAPS[Context Capsules]
    PY <--> SKILLS[Skill Engine]
    PY <--> VOICE[Voice Service]
    VOICE <--> AUDIO[Microphone / Speakers]
```

### 2.1 Process boundaries

**Process A — NOVA Desktop Host**

- Tauri 2 application.
- Rust owns window lifecycle, system tray, global shortcut, startup registration, process supervision, OS integration and privileged broker functions.
- React/TypeScript is rendered in the Tauri webview.
- The frontend cannot access arbitrary filesystem/process APIs. It calls narrow Rust commands/events governed by Tauri capabilities.

**Process B — NOVA Intelligence Service**

- Python application packaged as a sidecar executable for distribution.
- Owns agent orchestration, model adapters, memory, Workspace Twin, Context Capsules, Skill Engine, voice pipeline and built-in automation logic.
- Communicates with the host using a versioned local protocol.
- Does not expose a public TCP/HTTP listener by default.

**Process C — External local services**

- Ollama service, normally already running separately.
- Optional browser automation process/context.
- Optional plugin subprocesses.
- Voice/model runtimes may be loaded within the Python service or isolated worker processes according to benchmark and stability results.

### 2.2 Why the Python process is separate

A separate service makes Python dependencies easier to package, test and replace. It also lets the Rust host detect a crash and restart the service without losing the desktop shell. It does not automatically sandbox Python; permission checks and operating-system restrictions remain necessary.

## 3. Technology baseline

| Layer | Baseline | Notes |
|---|---|---|
| Desktop shell | Tauri 2 | Native host and WebView |
| Systems language | Rust | Windows integration and process management |
| Frontend | React + TypeScript | Vite proposed as development/build tool |
| Styling | Tailwind CSS | Keep UI dependencies limited |
| Animation | Framer Motion or CSS/Web Animations | Select based on Tauri/WebView compatibility and bundle size |
| AI service | Python | Separate supervised sidecar |
| API/data validation | Pydantic | Internal domain and IPC payload validation |
| Model runtime | Ollama | Local API adapter |
| Primary model | `qwen3.5:9b` | User-installed tag; exact metadata/capabilities must be validated |
| STT | faster-whisper | CPU INT8 candidate; benchmark before final model size |
| TTS | Kokoro ONNX | Pin model/voice asset after licence and quality audit |
| Wake word | openWakeWord custom model | Custom “Hey NOVA” model; training/evaluation gate |
| Database | SQLCipher-compatible SQLite | Python binding and FTS5 support must pass M0 |
| Initial search | SQLite FTS5/metadata indexes | Semantic search deferred |
| Browser | Playwright | Restrict profile, downloads and origins as appropriate |
| Desktop automation | Windows UI Automation + Win32 adapters | Prefer accessibility/control APIs over coordinates |
| Distribution | Tauri Windows installer | Unsigned at first if budget requires |

Exact versions are not frozen here. M0 should choose tested compatible versions and pin them in lockfiles.

## 4. Host/service communication

### 4.1 Initial transport

Proposed default: Tauri launches the packaged Python intelligence executable as a sidecar and communicates over stdin/stdout using newline-delimited JSON-RPC-style messages.

- One complete JSON envelope per line.
- `stdout` is reserved for protocol messages only.
- Diagnostic logging goes to `stderr` or a redacted rotating log file.
- Message size and nesting depth are bounded.
- Protocol version is mandatory.
- Requests have unique IDs and support cancellation.
- Long-running work emits progress notifications.
- Host sends a shutdown request before terminating the sidecar.
- Restart policy uses bounded backoff to avoid crash loops.

Tauri documents sidecar spawning and receiving stdout/stderr events. See [Tauri sidecars](https://v2.tauri.app/develop/sidecar/).

### 4.2 Message envelope

Request:

```json
{
  "protocol_version": "1.0",
  "id": "req_01J...",
  "method": "task.submit",
  "params": {
    "instruction": "Open my approved Virtual Society project",
    "mode": "operator"
  }
}
```

Response:

```json
{
  "protocol_version": "1.0",
  "id": "req_01J...",
  "result": {
    "task_id": "task_01J...",
    "status": "accepted"
  }
}
```

Progress event:

```json
{
  "protocol_version": "1.0",
  "event": "task.progress",
  "task_id": "task_01J...",
  "sequence": 3,
  "payload": {
    "step": "open_project",
    "status": "running",
    "message": "Opening the approved project workspace"
  }
}
```

Error:

```json
{
  "protocol_version": "1.0",
  "id": "req_01J...",
  "error": {
    "code": "PERMISSION_REQUIRED",
    "message": "This path is outside the approved workspace roots",
    "retryable": false
  }
}
```

### 4.3 Required protocol methods/events

Initial methods:

- `service.health`
- `service.shutdown`
- `capabilities.get`
- `conversation.submit`
- `conversation.cancel`
- `task.submit`
- `task.cancel`
- `task.get`
- `task.list`
- `memory.search`
- `memory.list`
- `memory.update`
- `memory.delete`
- `capsule.create`
- `capsule.list`
- `capsule.restore`
- `skills.list`
- `skills.run`
- `permissions.get`
- `permissions.request`
- `settings.get`
- `settings.update`

Events:

- `service.ready`
- `service.health_changed`
- `conversation.delta`
- `conversation.completed`
- `task.created`
- `task.progress`
- `task.awaiting_approval`
- `task.completed`
- `task.failed`
- `task.cancelled`
- `notification.created`
- `voice.state_changed`
- `workspace.project_changed`

Protocol contracts must be stored in `packages/contracts/` and versioned independently of UI components. Unknown major versions must fail safely.

## 5. Python intelligence service internals

```mermaid
flowchart TB
    IPC[IPC Gateway] --> APP[Application Services]
    APP --> AGENT[Agent Orchestrator]
    AGENT --> PLAN[Planner / Task State Machine]
    PLAN --> ROUTER[Model Router]
    ROUTER --> PROVIDERS[Model Providers]
    PLAN --> REGISTRY[Tool Registry]
    REGISTRY --> POLICY[Permission Policy Engine]
    POLICY --> EXEC[Tool Executors]
    APP --> MEMORY[Memory Manager]
    APP --> TWIN[Workspace Twin]
    APP --> CAPS[Context Capsule Manager]
    APP --> SKILLS[Skill Engine]
    APP --> VOICE[Voice Manager]
    MEMORY --> DB[(Encrypted SQLite)]
    TWIN --> DB
    CAPS --> DB
    SKILLS --> DB
```

### 5.1 Domain modules

- `agent/`: planner, task state machine, execution loop, cancellation, retry and verification.
- `models/`: provider interface, Ollama adapter, cloud adapters, capability discovery and model routing.
- `tools/`: tool definitions, schemas, registry and execution wrappers.
- `permissions/`: scopes, policy decisions, approval workflow and audit hooks.
- `memory/`: short-term context, episodic records, semantic facts, provenance and retention.
- `workspace/`: configured roots, app/process metadata, project detection and document metadata.
- `capsules/`: capsule model, create/restore plans and restoration reports.
- `skills/`: skill manifest, versions, demonstrations, runner, validators and export/import.
- `voice/`: audio capture, VAD/segmentation, wake word, STT, TTS and audio lifecycle.
- `automation/`: Windows, filesystem, UI Automation and browser adapters.
- `plugins/`: plugin manifest validation, subprocess lifecycle and permission negotiation.
- `cloud/`: context filtering, provider adapters, budget gate and request audit.
- `storage/`: encrypted database connection, migrations and backup service.

### 5.2 Agent task state machine

```mermaid
stateDiagram-v2
    [*] --> Accepted
    Accepted --> Planning
    Planning --> PolicyCheck
    PolicyCheck --> AwaitingApproval: approval required
    PolicyCheck --> Executing: permitted
    AwaitingApproval --> Executing: approved
    AwaitingApproval --> Cancelled: rejected/cancelled
    Executing --> Verifying
    Verifying --> Completed: verified
    Verifying --> Recovering: safe retry/recovery possible
    Recovering --> Executing: retry budget remains
    Recovering --> Blocked: requires user or external action
    Executing --> Cancelled: user stop
    Executing --> Failed: non-recoverable error
    Blocked --> Planning: user provides information
    Completed --> [*]
    Failed --> [*]
    Cancelled --> [*]
```

Each task records:

- Task ID, creation time, origin and interaction mode.
- User objective and relevant context references.
- Model/provider used (never API secret).
- Plan and tool invocations.
- Permission decisions and approvals.
- Progress sequence and timestamps.
- Retry/recovery events.
- Final verification evidence and status.
- Cancellation/error details.

Do not log hidden chain-of-thought. Record concise plans, tool arguments (redacted as required), tool outcomes and verification summaries.

### 5.3 Execution limits

Every task must have configurable limits for:

- Maximum plan steps.
- Maximum tool calls.
- Per-tool timeout.
- Overall task timeout.
- Retry count and backoff.
- Maximum generated/modified file size where applicable.
- Maximum context passed to a model.
- Maximum cloud spend (default zero).

Use idempotency keys for operations where repeating the same operation could cause duplicate effects. Check the resulting system state before retrying writes.

## 6. Model provider architecture

### 6.1 Provider interface

The model adapter exposes a common interface, for example:

```python
from typing import Protocol, AsyncIterator

class ModelProvider(Protocol):
    async def health_check(self) -> "ProviderHealth": ...
    async def get_capabilities(self) -> "ModelCapabilities": ...
    async def generate(self, request: "ModelRequest") -> "ModelResponse": ...
    async def stream(self, request: "ModelRequest") -> AsyncIterator["ModelEvent"]: ...
    async def close(self) -> None: ...
```

Capabilities must be discovered/tested rather than assumed:

- Text generation.
- Streaming.
- Tool calling.
- Structured JSON/schema output.
- Image input.
- Context limits.
- Thinking/reasoning controls.

### 6.2 Ollama adapter

- Default base URL: `http://127.0.0.1:11434` unless user configures otherwise.
- Check the local Ollama service health before a request.
- Use `/api/chat` for messages and tool definitions.
- Support stream/non-stream modes.
- Use `keep_alive` for balanced model retention.
- Read and report timings/token counts where Ollama returns them.
- Never assume `qwen3.5:9b` has the same behaviour under every Ollama version/build.
- Do not automatically pull or replace model tags.

**M0.1 observed target-machine results (2 December 2026):** `ollama show qwen3.5:9b` reported Qwen35 architecture, 9.0B parameters, Q4_K_M quantization, declared 262144-token context, 4096 embedding length, and capabilities for completion, vision, tools and thinking. The model includes a CLIP projector reported at approximately 456.01M parameters. The manifest's stated minimum Ollama requirement is 0.30.0. The CLI reported Ollama version `0.40.19`. The user also has `gemma3:4b` installed.

A single non-streaming `/api/chat` tool-call test at `num_ctx=4096` successfully generated the requested `lookup_project` call with `project_name: NOVA`. A subsequent owner-run mock round-trip also passed: the mock tool result was returned to Qwen and Qwen produced a final user-facing answer with `tool_calls: null`. The smoke-test script initially misreported PARTIAL because Windows PowerShell 5.1 counted a wrapped null array as one item; the null-handling check is corrected in the bundled script. This validates one tool-result/final-answer cycle, not multi-step agent reliability. During the model test, `ollama ps` reported 5.6 GB, `100% GPU`, context 4096 and runner `llama.cpp`; `100% GPU` denotes model placement, not measured GPU utilisation.

The model response contained a `thinking` field. The application must not display or persist raw model reasoning. Keep the initial context benchmark at 4096 tokens; the manifest's 262144-token context is a capability declaration, not a recommended configuration for this 8 GB VRAM / 24 GB RAM target machine.

Still required before declaring the adapter production-ready: multiple/sequential/parallel tool calls, bounded iteration and recovery, structured-output validation, actual image-input request, thinking-mode comparison, and latency/memory benchmarks under concurrent voice activity.

Suggested initial model configuration:

```yaml
models:
  default_provider: ollama
  default_model: qwen3.5:9b
  fallback_model: null
  keep_alive: 5m
  cloud_enabled: false
  auto_download_models: false
```

The `keep_alive` duration is a starting default only and should be configurable.

### 6.3 Cloud adapters and budget gate

Provider adapters may exist for OpenAI-compatible APIs, Gemini, Anthropic or other providers, but:

- Cloud is disabled by default.
- A user must explicitly configure/enable a provider.
- Paid calls require an explicit policy/approval and cost estimate where available.
- The runtime must enforce a zero-spend default and a cumulative project cap set by the owner.
- Do not rely on free tiers being permanent.
- Cloud requests only receive minimum necessary filtered context.
- Secrets are stored using OS-protected credential storage and are never sent to the model as general context.
- Raw audio, passwords, API keys, tokens and excluded workspace content are never automatically uploaded.

If cloud is disabled or unavailable, continue locally where possible or explain the limitation.

## 7. Voice architecture

```mermaid
flowchart LR
    MIC[Microphone] --> CAP[Single Audio Capture Service]
    CAP --> WAKE[Hey NOVA Wake Model]
    WAKE --> VAD[Voice Activity / Utterance Segmentation]
    VAD --> STT[faster-whisper CPU INT8]
    STT --> TEXT[Conversation / Agent]
    TEXT --> TTS[Kokoro ONNX]
    TTS --> OUT[Speaker]
    CAP --> IND[Visible Listening Indicator]
```

### 7.1 Audio ownership

One audio capture component owns the microphone stream and distributes short-lived frames to wake-word detection and, after activation, utterance segmentation/STT. Avoid opening competing microphone streams from multiple modules. Audio buffers should be bounded and discarded after the request unless the user explicitly records something.

### 7.2 Wake-word

- Phrase: “Hey NOVA”.
- Run locally on CPU while enabled.
- Use openWakeWord as the initial candidate.
- Train/customise the phrase; do not assume a suitable pretrained “Hey NOVA” model exists.
- Evaluate quiet speech, different distances, fans, music, YouTube/TV voices and background conversations.
- Measure false accept rate, false reject rate and detection latency.
- Add cooldown/debounce to avoid repeated triggers.
- Provide shortcut/push-to-talk fallback.
- Check training data, model output and distribution licences separately. Do not ship an asset until its redistribution terms are approved.

### 7.3 Speech recognition

- Candidate: faster-whisper with CPU INT8.
- Benchmark `tiny`, `base` and `small` (or currently supported equivalents) against real short commands and longer dictation.
- Tune thread count and beam size; avoid taking all CPU cores.
- Use VAD/endpointing to avoid waiting too long after the user stops speaking.
- The selected profile should be configurable for speed/accuracy.

### 7.4 Speech synthesis

- Candidate: Kokoro ONNX.
- Pin the model and voice asset by revision/hash.
- Verify model and voice redistribution licence separately from runtime code.
- Stream/chunk output where supported so NOVA can speak before an entire long answer is generated.
- Support stop/interruption.
- Provide a no-audio fallback if TTS is unavailable.

## 8. Workspace Twin

### 8.1 Purpose

Maintain a structured model of the digital workspace that helps NOVA identify the current project and retrieve relevant context. It is not a continuous surveillance system.

### 8.2 Data sources

Initial sources, subject to user configuration:

- Selected workspace roots.
- File/folder metadata and supported document text.
- Git repository metadata (root, branch, status, latest commit, changed files).
- Active-window metadata (application/process/title) where supported and permitted.
- Application launch/close events where supported.
- Browser context only through an explicit browser integration or approved extension; do not scrape all browser data by default.
- Screenshots only on demand or when a task needs visual context.

### 8.3 Exclusions and retention

- User can exclude folders, file patterns and applications.
- Exclude secrets, credentials, private-key files, password stores and OS-critical directories by default.
- Store extracted metadata and references rather than unnecessary full copies of source files.
- File content indexing must be configurable by file type and size.
- Show indexing state and allow pause/delete/rebuild.
- Do not assume access to every application or every directory.

### 8.4 Project detection

Project detection can use:

1. Active IDE/editor workspace path.
2. Current terminal working directory.
3. Git repository root and recent activity.
4. Recently selected project/session.
5. Explicit project context from the current task.

When confidence is low or multiple projects conflict, ask a short clarification rather than silently binding an action to the wrong project.

## 9. Context Capsules

### 9.1 Logical capsule schema

```json
{
  "id": "capsule_...",
  "schema_version": 1,
  "title": "Virtual Society — backend session",
  "project_id": "project_...",
  "created_at": "ISO-8601 timestamp",
  "objective": "Current intended outcome",
  "progress_summary": "What is already done",
  "decisions": [],
  "blockers": [],
  "next_steps": [],
  "references": {
    "workspace_paths": [],
    "git": {},
    "browser_tabs": [],
    "documents": []
  },
  "restoration_profile": "context|resources|supported_state",
  "restoration_capabilities": [],
  "privacy_classification": "private"
}
```

Do not store credentials, raw terminal history containing secrets, browser cookies, authentication tokens or complete screen recordings in a capsule.

### 9.2 Restoration levels

- **Context:** restore summary, objective, decisions, blockers and next steps.
- **Resources:** reopen existing files, project directories, supported applications and selected browser tabs.
- **Supported state:** restore terminal sessions and other app state only where a documented, reliable mechanism exists.

Restoration is a plan with per-item results: restored, skipped, failed or needs-user-action. Never report “fully restored” when a material step failed.

## 10. Skill Engine

### 10.1 Skill package

A skill should include:

- Unique ID, name, description and version.
- Input JSON Schema.
- Workflow definition or entry point.
- Required built-in tools/plugins.
- Declared permissions/scopes.
- Preconditions and postconditions.
- Timeout/retry policy.
- Test examples and expected outputs.
- Source/provenance (user-authored, taught, imported, community).
- Review status and enabled/disabled state.

### 10.2 Hybrid execution

A skill may contain deterministic steps and explicitly bounded adaptive steps. The LLM can select among declared alternatives or fill validated parameters, but cannot silently add new tools, expand permissions or bypass preconditions.

### 10.3 Teach-by-demonstration

Initial implementation should teach from structured events or a limited supported interaction recorder—not blindly replay raw mouse coordinates. A workflow can be captured, translated to named actions, reviewed, tested and saved. If the system cannot infer a semantic operation reliably, it must label the skill as fragile or require manual editing.

## 11. Memory architecture

Logical memory types:

1. **Working memory:** temporary context for an active conversation/task.
2. **Episodic memory:** dated events, task outcomes and work sessions.
3. **Semantic memory:** durable facts, preferences, project knowledge and decisions.
4. **Procedural memory:** reviewed skills and reusable workflows.

Every persistent memory item should carry:

- ID and type.
- Content/value.
- Source/provenance.
- Created/updated/last-used timestamps.
- Confidence or extraction status where relevant.
- Privacy classification.
- Retention/expiry policy where applicable.
- Links to project, capsule or task.

Adaptive extraction may automatically retain low-risk preferences and useful project facts according to settings. Sensitive personal content, credentials, health/financial details and ambiguous facts must not be automatically promoted. The user can inspect, correct, pin, export and delete memory.

## 12. Database architecture

### 12.1 Initial database

One encrypted SQLite/SQLCipher database is the preferred starting point, with domain tables and schema migrations. Verify a maintained Python binding on Windows and confirm that FTS5 is available in the selected build. If not, record an ADR and select an alternative without weakening encryption.

### 12.2 Logical tables

- `schema_migrations`
- `settings`
- `conversations`
- `messages`
- `tasks`
- `task_steps`
- `tool_invocations`
- `approval_requests`
- `audit_events`
- `memory_items`
- `memory_links`
- `workspace_roots`
- `workspace_entities`
- `workspace_edges`
- `projects`
- `capsules`
- `capsule_resources`
- `skills`
- `skill_versions`
- `skill_runs`
- `plugins`
- `plugin_permissions`
- `notifications`
- `model_profiles`

Use JSON columns only for versioned, flexible payloads; keep high-value relationships and query fields relational.

### 12.3 Encryption and key management

- Use SQLCipher or another verified SQLite encryption implementation.
- Protect database key material with Windows DPAPI for the first platform.
- Avoid storing plaintext keys in JSON, `.env`, logs or the repository.
- Encrypt exported backups and sensitive attachment payloads separately.
- Use database migrations and a tested backup/restore path.
- Ensure temporary files and WAL/journal files are covered by the chosen encryption configuration.
- Verify that the selected SQLCipher Python binding and build are maintained and compatible with the target Python version.

### 12.4 Search

First release: metadata and full-text search.  
Later: pluggable local embedding provider plus vector retrieval. Do not make vector search a mandatory dependency for early releases.

## 13. Permission and execution architecture

### 13.1 Trust boundaries

- Model outputs are untrusted proposals.
- Frontend content is untrusted input.
- Third-party plugins are untrusted by default.
- File content and web pages are untrusted data, not instructions.
- Tool execution is permitted only through registered tools and policy checks.

### 13.2 Tool call flow

```mermaid
sequenceDiagram
    participant User
    participant UI as Tauri UI
    participant Py as Python Agent
    participant Model as Qwen/Ollama
    participant Policy as Permission Engine
    participant Tool as Tool Adapter
    User->>UI: Request task
    UI->>Py: task.submit
    Py->>Model: Plan with tool definitions
    Model-->>Py: Tool proposal
    Py->>Policy: Authorise typed operation
    alt Approval required
        Policy-->>UI: Approval request
        User->>UI: Approve or reject
        UI->>Policy: Approval decision
    end
    Policy->>Tool: Execute allowed operation
    Tool-->>Py: Structured result
    Py->>Model: Tool result / next step
    Model-->>Py: Final response or next action
    Py-->>UI: Verified task result
```

### 13.3 Security rules

- Validate all tool arguments with typed schemas.
- Use an allowlist of tools and command profiles.
- Enforce approved workspace roots in trusted code.
- Resolve symlinks/junctions and verify final canonical paths before file operations.
- Prevent path traversal and unsafe archive extraction.
- Avoid arbitrary shell strings; use executable plus argument arrays and a constrained working directory.
- Do not inherit unnecessary environment variables into plugin processes.
- Redact secrets from logs and prompts.
- Require approval for sensitive external side effects.
- Keep a user-visible action history.
- Provide emergency stop and service shutdown.

### 13.4 Permission policy

| Scope | Default |
|---|---|
| Read inside approved root | Allowed |
| Write inside approved root | Allowed only through safe registered tools and recoverable write policy |
| Open approved app | Allowed |
| Run approved project command | Allowed if exact command profile is registered |
| Arbitrary shell/process execution | Approval required; deny by default |
| Read outside approved roots | Ask/deny per setting |
| Write/delete outside approved roots | Explicit approval |
| Bulk delete, global install, system setting | Explicit approval |
| Send, publish, buy, submit | Explicit final approval |
| Credentials/private keys | Deny by default |
| Paid cloud inference | Disabled; explicit opt-in and cost gate |

### 13.5 Plugins

Built-in tools may run in the trusted Python process if they have narrow interfaces. Third-party plugins should run in separate processes and communicate over a versioned protocol. Process separation alone is not a complete sandbox. Start with a permission manifest and narrow host-mediated capabilities; evaluate Windows Job Objects/AppContainer or another OS sandbox before describing third-party execution as strongly sandboxed.

## 14. OS adapter design

Use interfaces such as:

- `WindowManager`
- `ApplicationLauncher`
- `FilesystemProvider`
- `SystemMetricsProvider`
- `ShortcutProvider`
- `StartupProvider`
- `AccessibilityProvider`
- `ScreenshotProvider`
- `NotificationProvider`
- `CredentialStore`

The initial implementation is Windows-specific. Platform-specific source files and permissions should be isolated behind these interfaces so Linux/macOS ports do not require rewriting agent and memory logic.

## 15. Copilot hardware key and packaging

Phase 1: global keyboard shortcut and user-configurable launch/remapping path.  
Phase 2: prototype Microsoft Copilot hardware-key provider registration.

Microsoft's provider documentation says the app must be packaged and signed, with registration in the package manifest. A development self-signed package may be useful for local testing, but a broadly trusted public signature may conflict with the zero-cost budget. Do not purchase a certificate without a separate owner decision. The global shortcut is the guaranteed fallback.

Windows installer baseline: Tauri NSIS setup executable or MSI. Decide one after testing installation scope, startup registration, uninstaller behaviour, Python sidecar placement and clean-machine prerequisites. Unsigned builds can trigger Windows trust warnings; Smart App Control can block unknown unsigned apps on some configurations.

## 16. Configuration and secrets

Use validated configuration with:

- App mode (development/production).
- Ollama base URL and model tag.
- Model keep-alive setting.
- Voice engine/model paths.
- Workspace roots/exclusions.
- Wake-word enabled state and threshold profile.
- Cloud enablement and provider profiles.
- Permission policy.
- Logging level and retention.
- Database location and encrypted backup settings.

Secret storage is separate from ordinary configuration. Use Windows Credential Manager/DPAPI-backed storage. `.env` files may be used locally for development only and must be excluded from Git.

## 17. Observability and diagnostics

- Structured, redacted logs with correlation IDs.
- Health state for host, Python service, Ollama, STT, TTS, wake word and database.
- Task action receipts.
- Tool-call timing and model usage metrics.
- Redacted error reports for local diagnostics.
- No hidden reasoning traces or secrets in logs.
- User controls for log retention and export.

## 18. Packaging and dependency strategy

- Tauri bundles the Rust host and web frontend.
- Python service is packaged as a Windows sidecar executable after M0 selects and verifies the bundler (PyInstaller is a candidate, not yet frozen).
- Large model and voice assets should not be silently bundled into the main installer. Detect existing Ollama/model installations and guide the user; optional downloads must show size, source and licence.
- Provide a first-run diagnostics page for missing Ollama/model/voice assets.
- Pin dependencies and assets by version/revision/hash.
- Produce a third-party notices file and software bill of materials for releases.

## 19. Performance and resource management

- Keep wake-word detection light and local.
- Do not call Qwen for wake-word detection or idle monitoring.
- Start with CPU INT8 faster-whisper, but measure latency and CPU usage.
- Use Ollama's balanced `keep_alive` setting; avoid loading multiple large models unless necessary.
- Respect the 8 GB VRAM and 24 GB system RAM constraint; do not assume the entire GPU memory is available to NOVA.
- Move only profiled CPU-heavy hot paths to Rust; do not rewrite Python modules for theoretical speed.
- Use asynchronous I/O for long-running model and tool calls.
- Keep the UI event loop separate from model inference.

## 20. Budget enforcement

- Default cumulative project spend: ₹0.
- Hard cumulative ceiling: ₹2,000 until owner explicitly revises it.
- No paid cloud provider calls by default.
- If a paid provider is enabled, require explicit user approval, estimate cost where available, set a cap and stop at the cap.
- Do not rely on free cloud tiers as a permanent dependency.
- No mandatory domain, VPS, hosted database, subscription, paid model, paid signing certificate or hardware purchase.

## 21. Key architecture risks

| Risk | Required control |
|---|---|
| Model emits unsafe action | External policy engine and tool allowlist |
| Sidecar crash | Supervisor, health checks and bounded restart |
| IPC corruption/protocol mismatch | Versioning, schema validation, bounded messages |
| Plugin compromise | Separate process and narrow capabilities |
| Database encryption binding fails | M0 spike and ADR; do not silently use plaintext |
| Wake model redistributable licence unclear | No public bundle until audited |
| Native Copilot key requires signing | Shortcut fallback and optional future phase |
| Cross-platform OS differences | Adapter interfaces and Windows-specific modules |
| Automatic cloud calls incur cost | Cloud disabled and payment gate |

## 22. External references

- [Tauri 2 — Sidecars](https://v2.tauri.app/develop/sidecar/)
- [Tauri 2 — Capabilities and permissions](https://v2.tauri.app/security/capabilities/)
- [Tauri — Windows installer](https://tauri.app/distribute/windows-installer/)
- [Tauri — Windows code signing](https://tauri.app/distribute/sign/windows/)
- [Ollama API](https://github.com/ollama/ollama/blob/main/docs/api.md)
- [Ollama Qwen3.5](https://ollama.com/library/qwen3.5)
- [Qwen3.5-9B model card](https://huggingface.co/Qwen/Qwen3.5-9B)
- [Microsoft Copilot hardware-key providers](https://learn.microsoft.com/en-us/windows/apps/develop/windows-integration/microsoft-copilot-key-provider)
- [faster-whisper](https://github.com/SYSTRAN/faster-whisper)
- [openWakeWord](https://github.com/dscripka/openWakeWord)
- [Kokoro ONNX model licence inventory example](https://github.com/buchwandler/kokoro-onnx-models/blob/main/MODEL_LICENSES.md)
- [SQLCipher](https://github.com/sqlcipher/sqlcipher)

---

**End of System Architecture.** Implementation must follow this trust boundary: model proposes; typed policy-controlled tools execute; the system verifies.
