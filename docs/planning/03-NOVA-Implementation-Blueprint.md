# NOVA — Implementation Blueprint

**Document version:** 0.1  
**Date:** 2 December 2026  
**Status:** Ready for M0 validation and repository bootstrap  
**Target:** Windows 11 first, zero-cost development path

---

## 1. Implementation strategy

Build NOVA incrementally as a modular product. Do not attempt to implement all planned capabilities in one large agent-generated change. Each milestone must be independently buildable, testable and committed.

The implementation must respect the architecture boundary:

- **Rust/Tauri:** desktop host, lifecycle, process supervision, system tray, global shortcut, OS boundary and trusted host commands.
- **React/TypeScript:** interface, orb states, conversations, dashboard and notifications.
- **Python:** intelligence, model adapters, voice, memory, Workspace Twin, Context Capsules, Skill Engine and automation orchestration.
- **Ollama:** local model runtime.

The model may propose actions. It must never become the authority that approves its own permissions.

## 2. M0 — Technical validation spikes (first milestone)

M0 comes before building the full application. The purpose is to remove the high-risk unknowns with small, disposable prototypes.

### M0.1 — Inspect the actual Qwen installation

User's terminal screenshot showed:

```text
NAME          SIZE
qwen3.5:9b    6.6 GB
gemma3:4b     3.3 GB

ollama version is 0.40.19
```

Run:

```powershell
ollama show qwen3.5:9b
ollama show --modelfile qwen3.5:9b
ollama ps
```

Also verify the local API:

```powershell
Invoke-RestMethod http://127.0.0.1:11434/api/tags
```

Create a small validation harness that checks:

1. Health check and model availability.
2. Simple conversation round trip.
3. Streaming response.
4. Tool-call request and correctly structured tool response.
5. Structured JSON output against a schema.
6. Image input, if the installed tag/runtime is expected to support it.
7. Cancellation/timeout behaviour.
8. Cold-start and warm-request latency.
9. VRAM/RAM usage while the model is loaded.

Do not auto-update Ollama, pull a different model or overwrite the current tag during this spike. If the installed build lacks a required feature, record the exact failure and make a controlled update recommendation.

**Exit criteria:** a checked-in report identifies the exact model tag, manifest/quantization if exposed, template/capabilities, local API behaviour, measured resource use and known limitations.

### M0.2 — Complete the Qwen tool round-trip smoke test

Run `test-qwen-tool-roundtrip.ps1` against the local Ollama endpoint. The test must:

- Receive exactly one expected `lookup_project(project_name=NOVA)` tool call.
- Execute only a mock registry lookup (no real file access or OS action).
- Append the assistant tool-call message and the mock tool result in Ollama's expected message format.
- Receive a final user-facing response with no further tool calls.
- Correctly distinguish `tool_calls: null` from a non-empty tool-call array in Windows PowerShell 5.1.

**Observed result (2 December 2026):** the owner-provided screenshot shows the complete single-tool cycle and a final response with `tool_calls: null`. The original harness printed PARTIAL due to null-array counting; the bundled script has been corrected. The corrected script should be rerun to confirm its final PASS label.

**Exit criteria:** corrected harness prints `Overall result: TOOL ROUND-TRIP PASS`; the mock function result is reflected in the final answer. This is a smoke test only, not proof of robust multi-step planning or permission enforcement.

### M0.3 — Prove Tauri sidecar lifecycle and IPC


Create the smallest possible Tauri 2 shell and a tiny Python sidecar that:

- Starts from the Tauri host.
- Receives a versioned request.
- Returns a response.
- Emits progress events.
- Writes logs to stderr rather than protocol stdout.
- Responds to a health check.
- Shuts down cleanly.
- Can be cancelled or restarted after an intentional crash.

Test packaged sidecar execution, not only a development Python interpreter invocation.

**Exit criteria:** repeatable start/request/response/stop test; no orphan process after normal shutdown; bounded restart on crash; protocol test passes.

### M0.4 — SQLCipher/Python binding spike

Test candidate bindings on Windows with the intended Python version.

Required tests:

- Create encrypted DB.
- Reopen with correct key.
- Fail to read with incorrect key.
- Confirm database and journal/WAL files are covered by expected encryption behaviour.
- Verify FTS5 availability in the build.
- Run migrations and backup/restore.
- Bundle into a clean test environment.
- Protect/retrieve key through DPAPI.

**Exit criteria:** maintained binding selected, licence reviewed, test suite passing and packaging documented. If none passes, create an ADR and investigate an alternative encrypted storage design. Do not silently switch to plaintext SQLite.

### M0.5 — Voice feasibility benchmark

Build independent micro-prototypes; do not integrate into the full desktop UI yet.

**faster-whisper:**
- Test CPU INT8 profiles using at least two model sizes.
- Test short commands, technical vocabulary, noisy room audio and longer speech.
- Measure real-time factor, CPU utilisation, memory and word error on a small labelled sample.
- Tune thread count to avoid saturating the laptop.

**Kokoro ONNX:**
- Pin a candidate model/voice revision.
- Verify code, model and voice asset licences separately.
- Measure time to first audio, generation speed, memory and subjective intelligibility.
- Verify interruption/stop behaviour.

**openWakeWord:**
- Confirm custom “Hey NOVA” training route.
- Check training environment and data licensing.
- Create a small evaluation set containing positive samples and hard negatives (ordinary conversation, similar phrases, media playback, fans/noise).
- Measure false accepts, false rejects and detection latency.
- Provide keyboard/push-to-talk fallback regardless of results.

**Exit criteria:** an M0 report with repeatable measurements, chosen candidate settings and explicit licence notes. Do not ship wake-word or voice assets until redistribution is cleared.

### M0.6 — Installer and Copilot-key feasibility

- Produce a basic unsigned Tauri Windows installer.
- Test installation, launch, update/replace, uninstall and user-data preservation.
- Test global shortcut and startup option.
- Prototype native Copilot provider registration separately.
- Record package identity, signing and Smart App Control implications.

**Exit criteria:** installer works for local testing; user has a reliable shortcut fallback; native Copilot-key path is either demonstrated or documented as deferred. Do not purchase a signing certificate.

### M0.7 — Dependency/licence inventory

Create `THIRD_PARTY_NOTICES.md` and `licenses/` records for:

- Rust crates.
- npm packages.
- Python packages.
- model weights.
- TTS voice files.
- wake-word model and training data.
- fonts, icons and UI assets.
- browser/automation libraries.

**Exit criteria:** no dependency or asset is included in a public build without a reviewed licence and required attribution.

## 3. Repository bootstrap

Repository: `nova-desktop` (new repository; owner creates it under their GitHub account).

Proposed repository layout:

```text
nova-desktop/
├── apps/
│   ├── desktop/
│   │   ├── src/
│   │   │   ├── app/
│   │   │   ├── components/
│   │   │   ├── features/
│   │   │   │   ├── orb/
│   │   │   │   ├── conversation/
│   │   │   │   ├── tasks/
│   │   │   │   ├── memory/
│   │   │   │   └── skills/
│   │   │   ├── hooks/
│   │   │   ├── lib/
│   │   │   └── styles/
│   │   ├── src-tauri/
│   │   │   ├── src/
│   │   │   │   ├── commands/
│   │   │   │   ├── lifecycle/
│   │   │   │   ├── process_manager/
│   │   │   │   ├── permissions/
│   │   │   │   ├── platform/windows/
│   │   │   │   └── ipc/
│   │   │   ├── capabilities/
│   │   │   └── binaries/
│   │   └── package.json
│   └── intelligence/
│       ├── nova/
│       │   ├── app/
│       │   ├── agent/
│       │   ├── models/
│       │   ├── tools/
│       │   ├── permissions/
│       │   ├── memory/
│       │   ├── workspace/
│       │   ├── capsules/
│       │   ├── skills/
│       │   ├── voice/
│       │   ├── automation/
│       │   ├── plugins/
│       │   ├── cloud/
│       │   ├── storage/
│       │   └── observability/
│       ├── tests/
│       ├── pyproject.toml
│       └── README.md
├── packages/
│   ├── contracts/
│   │   ├── json-schema/
│   │   └── examples/
│   ├── skill-sdk/
│   └── plugin-sdk/
├── docs/
│   ├── PRD.md
│   ├── system-architecture.md
│   ├── implementation-blueprint.md
│   ├── security-model.md
│   ├── third-party-notices.md
│   └── adr/
├── scripts/
├── tests/
│   ├── integration/
│   └── packaging/
├── .github/workflows/
├── LICENSE
├── README.md
├── SECURITY.md
├── CONTRIBUTING.md
└── THIRD_PARTY_NOTICES.md
```

The repository may be simplified if a folder would be empty for multiple milestones. Do not create placeholder architecture without an owner or tests.

### Bootstrap standards

- Use a lockfile for every dependency manager.
- Pin direct dependencies and constrain compatible ranges.
- Use a Python virtual environment; `uv` is a proposed environment/lock tool if compatible with the selected Python packaging path.
- Use pnpm or npm consistently; do not mix lockfiles.
- Use Rust stable toolchain and commit `rust-toolchain.toml` after selecting a tested version.
- Keep development configuration separate from production configuration.
- Never commit local model files, voice weights, credentials, user data or database files.
- Add `.gitignore`, `.env.example` without secrets, licence and security policy during bootstrap.

## 4. Milestone plan

### M1 — Desktop shell and service contract

**Goal:** establish the application skeleton and prove the three-language architecture.

Tasks:

1. Create Tauri 2 + React + TypeScript project.
2. Apply minimal NOVA shell styling and floating orb states.
3. Add tray integration and configurable global shortcut.
4. Add Rust lifecycle manager for the Python sidecar.
5. Implement versioned IPC protocol and shared JSON Schema contracts.
6. Implement Python service health endpoint/method.
7. Add clean shutdown, crash detection and bounded restart.
8. Add UI service-status states and diagnostics.

**Acceptance criteria:**

- Desktop application opens and remains responsive.
- Floating orb can expand/collapse.
- Shortcut opens the interaction panel.
- Python service starts and health status appears.
- Host can send a request and receive a response.
- Python crash does not crash the desktop shell.
- No orphaned sidecar after normal exit.
- IPC schema tests pass.

### M2 — Local model and conversation

**Goal:** connect NOVA to Qwen through a provider adapter.

Tasks:

1. Implement `ModelProvider` protocol.
2. Implement Ollama adapter.
3. Add model discovery/health checks.
4. Add streaming text generation.
5. Add conversation persistence.
6. Add cancellation/timeouts.
7. Add structured output and tool-call test harness.
8. Add model capability profile and failure states.
9. Add configurable keep-alive and model tag.

**Acceptance criteria:**

- NOVA detects an already installed `qwen3.5:9b` model.
- No model is pulled automatically.
- User can send a message and see a streaming response.
- A failed Ollama service is reported clearly.
- Tool calls are parsed and validated but initially run only against mock tools.
- Conversation survives an application restart.

### M3 — Safe tool execution and desktop basics

**Goal:** make NOVA a useful operator without arbitrary system access.

Tasks:

1. Build tool registry and input/output schemas.
2. Implement permission policy checks and approval cards.
3. Add workspace root selection and canonical path validation.
4. Add application launcher.
5. Add file search/read/create/update tools.
6. Add system status tool.
7. Add task state machine, progress, cancellation and action receipts.
8. Add bounded retry and result verification.
9. Add emergency stop.

**Acceptance criteria:**

- Read/write tasks operate only in approved roots.
- Path traversal and symlink escape tests fail safely.
- Arbitrary shell commands are denied by default.
- Tool execution does not depend on model-supplied permission claims.
- User can see task steps and cancel a task.
- NOVA reports success only when the tool verifies it.
- Every material action has an action receipt.

### M4 — Voice system

**Goal:** make NOVA usable hands-free without cloud audio processing.

Tasks:

1. Implement single microphone capture owner.
2. Add local wake-word worker and status indicator.
3. Integrate faster-whisper CPU INT8 profile.
4. Integrate Kokoro ONNX TTS adapter.
5. Add utterance endpointing/VAD.
6. Add interruption and speech cancellation.
7. Add audio device selection and test loop.
8. Add custom Hey NOVA model only after M0 license and detection benchmark gates.

**Acceptance criteria:**

- Voice request works entirely locally.
- Microphone status is always visible while capturing.
- Raw audio is not retained by default.
- TTS can be interrupted.
- Push-to-talk/shortcut works even if wake-word model is unavailable.
- CPU usage does not permanently saturate the laptop during idle wake detection.

### M5 — Memory and Context Capsules

**Goal:** preserve continuity across work sessions.

Tasks:

1. Select and package SQLCipher binding.
2. Implement DPAPI-protected key storage.
3. Create migrations and encrypted backup/restore.
4. Implement memory types and provenance.
5. Implement memory inspection/edit/delete UI.
6. Implement capsule create/list/view.
7. Implement context-only restoration.
8. Add resource restoration for supported applications/files/tabs.
9. Add restoration report and retry-safe actions.

**Acceptance criteria:**

- Database cannot be opened without correct key.
- Backup/restore works on a clean profile.
- Memory has source and timestamps.
- User can delete a selected memory and verify deletion.
- Capsule accurately restores objective, progress, decisions and next steps.
- Unsupported state is reported as skipped, not falsely restored.

### M6 — Workspace Twin and Skill Library

**Goal:** create context-aware project understanding and reusable automation.

Tasks:

1. Implement approved workspace root indexer.
2. Add file metadata, Git and supported document extractors.
3. Add active project detection using workspace/terminal context.
4. Add event-based application metadata tracking.
5. Add exclusions and index pause/delete.
6. Add screenshot capture on demand.
7. Implement skill manifest and typed parameters.
8. Implement skill review/test/enable flow.
9. Add hybrid deterministic/adaptive skill execution.
10. Add repeated-workflow suggestions.

**Acceptance criteria:**

- NOVA identifies a selected project using available evidence and states uncertainty.
- Excluded folders are not indexed.
- Visual screenshots are not taken continuously.
- New skills cannot run before review/approval.
- Skill permissions cannot expand during adaptive execution.
- Skills are versioned and export/import includes manifest and licence/provenance.

### M7 — Plugins, cloud adapters and proactive features

**Goal:** make NOVA extensible without sacrificing privacy and safety.

Tasks:

1. Define plugin manifest and SDK.
2. Launch plugin subprocesses with restricted environment and narrow IPC.
3. Add permission review and plugin disable/terminate controls.
4. Add cloud provider interface.
5. Add context minimisation/filtering.
6. Add cloud budget gate, default disabled.
7. Add important notifications and user-controlled suggestions.
8. Add additional research/study/document workflows.

**Acceptance criteria:**

- Plugin permissions are visible before activation.
- Plugin crash cannot crash the host or core Python service.
- Paid cloud use is impossible unless explicitly enabled and authorised.
- Cloud request payloads are logged as redacted audit metadata.
- User can disable cloud and all core local features continue working.

### M8 — Release hardening

**Goal:** prepare a public open-source Windows release.

Tasks:

1. Produce reproducible Windows build pipeline.
2. Build unsigned Tauri installer.
3. Test fresh install, upgrade, uninstall and user-data preservation.
4. Produce dependency and model/asset notices.
5. Produce SBOM.
6. Add README, contribution guide, security policy and supported feature matrix.
7. Add crash diagnostics and log export.
8. Add recovery and migration tests.
9. Run security review and permission abuse tests.
10. Create GitHub release with checksums and source tag.

**Acceptance criteria:**

- Clean install works without developer tooling.
- No paid service required for core features.
- No sensitive data is committed or bundled.
- Third-party licences/attributions are included.
- Known Windows unsigned-installer trust warning is documented.
- Critical tests pass in CI and on the target laptop.

## 5. Test strategy

### 5.1 Rust tests

- Unit tests for host lifecycle state.
- Process supervisor tests with fake child processes.
- IPC parser/schema compatibility tests.
- Permission/capability tests.
- Shortcut and tray integration tests where automation permits.

### 5.2 Frontend tests

- Component tests for orb states and dashboard.
- Interaction tests for conversation, cancellation and approvals.
- Accessibility and keyboard navigation tests.
- UI state tests when Python service is disconnected or slow.

### 5.3 Python tests

- Unit tests for provider adapters using mocked HTTP responses.
- Agent state-machine tests.
- Tool schema and policy tests.
- Memory extraction/provenance/retention tests.
- Capsule serialization/restoration tests.
- Skill manifest and permission validation tests.
- Voice adapters tested with fixtures/mocks.
- Database migration, encryption and backup/restore tests.

### 5.4 Integration tests

- Tauri host ↔ Python sidecar.
- Python ↔ Ollama.
- Python ↔ encrypted database.
- Agent ↔ tool policy ↔ executor.
- Voice capture ↔ wake/STT/TTS pipeline.
- Skill runner ↔ plugin process.

### 5.5 Security tests

- Path traversal and symlink escape.
- Prompt injection in web pages and documents.
- Model attempts to call unregistered tools.
- Model attempts to access files outside approved roots.
- Tool argument type confusion.
- Oversized IPC messages and malformed JSON.
- Plugin process environment leakage.
- Secret redaction in logs.
- Cloud data filtering.
- Retry/idempotency tests for writes.
- Emergency stop while a task is executing.

### 5.6 Hardware benchmark tests

Record baselines on the target laptop for:

- App startup and idle RAM/CPU.
- Python sidecar startup.
- Qwen cold-start and warm latency.
- Tool-call success rate over a fixed evaluation suite.
- Wake-word CPU use and false-trigger rate.
- STT latency and CPU usage.
- TTS time-to-first-audio and generation speed.
- Combined resource use when Ollama, STT, TTS and desktop UI are active.

Do not establish arbitrary performance guarantees before measuring the baseline.

## 6. Development workflow

1. Read the PRD, architecture and decision register before implementing a feature.
2. Work on one milestone or one vertical slice at a time.
3. Write acceptance tests with the feature, not after it.
4. Keep PRs/changes small enough to review.
5. Run formatting, linting, type checks and tests for each affected language.
6. Run relevant integration tests before marking a milestone complete.
7. Update the docs when interfaces, permissions or behaviour change.
8. Record architecture changes as ADRs.
9. Commit every coherent, tested milestone or atomic feature; do not claim completion before the commit and verification output exist.
10. Do not add placeholder implementations that look complete but return fabricated success.

Suggested commit styles:

- `chore: bootstrap NOVA desktop workspace`
- `feat(desktop): add floating orb shell`
- `feat(ipc): add versioned Python sidecar protocol`
- `feat(models): add Ollama provider adapter`
- `feat(agent): add task lifecycle and cancellation`
- `feat(security): enforce approved workspace roots`
- `test(voice): add CPU transcription benchmark`

## 7. Model usage guidance for implementation agents

Use an efficient model for routine, well-scoped edits, mechanical refactors, tests and documentation updates. Escalate to a stronger reasoning/coding model for:

- Cross-language IPC design changes.
- Rust process lifecycle and concurrency bugs.
- Windows native integration and Copilot-key provider work.
- Security/permission model changes.
- SQLCipher key management and migration design.
- Complex agent state-machine or recovery logic.
- Packaging/debugging failures spanning Rust, Python and Node.

The implementation agent must not silently make architectural changes because a simpler pattern is easier to generate. It should identify conflicts with the specs, propose an ADR and wait for a product decision when the change affects user-visible behaviour, privacy, security or cost.

## 8. Suggested initial development setup

On the Windows development machine:

- Git.
- Rust stable toolchain and MSVC build prerequisites.
- Node.js LTS and one selected package manager.
- Python version chosen after checking all AI/database packages.
- Ollama and the existing Qwen model.
- Visual Studio Build Tools/Windows SDK components required by Rust/Tauri.
- A code editor/IDE.

Do not install every voice/model dependency globally. Use isolated environments and pinned dependencies.

Initial local checks:

```powershell
ollama list
ollama show qwen3.5:9b
ollama --version
```

The project should detect and report Ollama availability; it should not install Ollama or pull multi-gigabyte models without user consent.

## 9. GitHub and open-source release plan

- Create a new public repository named `nova-desktop` unless the owner later chooses another name.
- Use Apache 2.0 for NOVA-owned code.
- Add `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md` if desired, `SECURITY.md`, issue templates and pull-request template.
- Use public repository CI where appropriate; verify current GitHub plan limits.
- Do not store personal logs, workspace data, model caches or secrets in repository artifacts.
- Include `THIRD_PARTY_NOTICES.md` and `SBOM` in releases.
- Publish unsigned installer artifacts initially if signing is outside the budget; document trust warnings and checksums.

## 10. Budget controls

| Item | Budget decision |
|---|---|
| Local tools and source dependencies | Free/open-source only unless approved |
| Model runtime and existing Qwen | Reuse existing installation |
| Cloud APIs | Disabled by default; paid use requires explicit approval |
| Hosted server/database | Not required |
| Domain | Not required |
| Code-signing certificate | Do not buy under current plan |
| Hardware | No new purchase |
| Project spend | ₹0 target; do not exceed ₹2,000 cumulative without a new explicit decision |

Potential free-tier services must be treated as optional conveniences, not essential infrastructure. Free quotas and terms can change.

## 11. Definition of done

A milestone is complete only when:

- Acceptance criteria pass.
- Relevant tests are present and passing.
- Errors are handled and surfaced honestly.
- Permissions are enforced outside model output.
- No secrets or user data are committed.
- Documentation and contracts are updated.
- Licensing has been reviewed for added dependencies/assets.
- Relevant benchmark/regression results are recorded.
- A coherent Git commit exists and its hash is recorded.

## 12. Immediate next action: confirm the corrected M0.2 harness, then continue M0

The owner has already supplied screenshots confirming the Qwen metadata inspection, single tool-call generation and one mock tool-result/final-answer cycle. The original M0.2 smoke-test script misclassified `tool_calls: null` because of Windows PowerShell 5.1 null-array counting. The bundled script now explicitly filters null entries.

Re-run the corrected script from PowerShell:

```powershell
powershell -ExecutionPolicy Bypass -File ".\test-qwen-tool-roundtrip.ps1"
```

Expected final line: `Overall result: TOOL ROUND-TRIP PASS`. Then proceed to M0.3 sidecar/IPC, M0.4 encrypted database, M0.5 voice, M0.6 installer/Copilot-key feasibility and M0.7 dependency/licence inventory. Do not start M1 feature development until critical M0 gates have documented results or an explicit accepted deferral.

---

**End of Implementation Blueprint.** Do not start M1 feature development until the critical M0 gates—model/tool calling, sidecar lifecycle/IPC, encrypted storage and licensing—have a documented result or an explicit accepted deferral.
