# NOVA — Product Requirements Document (PRD)

**Product:** NOVA — Personal AI Desktop Operator  
**Document version:** 0.1  
**Date:** 2 December 2026  
**Status:** Discovery baseline; requirements ready for technical validation  
**Initial platform:** Windows 11  
**Project licence:** Apache License 2.0 (NOVA code only; third-party assets retain their own licences)  
**Budget:** ₹0 target; ₹2,000 cumulative hard ceiling unless the owner explicitly revises it

---

## 1. Executive summary

NOVA is an open-source, local-first AI desktop operator for Windows. It is designed to understand a user's digital workspace, preserve the continuity of work across sessions, learn reusable workflows and execute multi-step tasks through natural language and voice.

NOVA is not intended to be a chat window that merely explains how to use a computer. Its central promise is to help accomplish work by combining a reasoning model, structured context, permissioned tools, reliable execution and outcome verification.

The product is quiet by default. The user can summon it through a floating desktop orb, a global shortcut, the laptop's Copilot key (initially through a shortcut/remapping path), or the custom wake phrase “Hey NOVA”. NOVA should communicate briefly for simple actions and provide more detail for complex work, failures and approvals.

The defining product system combines three capabilities:

1. **Digital Workspace Twin:** a structured, privacy-controlled model of projects, applications, files, work sessions and relevant activity.
2. **Context Capsules:** save points for work, preserving objectives, progress, decisions, blockers, relevant files and restorable application state where supported.
3. **Personal Skill Library:** reusable workflows NOVA can learn from explicit demonstrations or suggest from repeated patterns, then execute deterministically with bounded intelligent adaptation.

The initial AI runtime is Ollama with the user's existing `qwen3.5:9b` model. The architecture must not be hard-wired to one model provider. Core features must work without paid cloud APIs.

## 2. Vision and product principles

### 2.1 Vision statement

**NOVA understands the work, remembers the context and safely helps complete the next step.**

### 2.2 Product principles

- **Quiet by default:** no unnecessary speech, interruptions or persistent pop-ups.
- **Autonomous within boundaries:** complete permitted tasks without requesting approval for every harmless step.
- **User remains in control:** the user controls workspace roots, memory, cloud use, plugins, permissions and retention.
- **Local-first:** essential functionality is available using local services and local models.
- **Context over surveillance:** preserve useful structured context; do not record the entire screen or microphone continuously by default.
- **Action over suggestion:** where a safe, supported tool exists, NOVA should be able to do the task rather than only describe it.
- **Verification over assertion:** NOVA must check results and must not claim that an operation succeeded unless the tool confirms it.
- **Extensible, not tightly coupled:** models, voice engines, automation adapters and plugins can be replaced.
- **Open and auditable:** dependencies, model assets, permissions and execution history are documented.
- **Zero-cost by default:** do not make paid services a dependency.

## 3. Target users and usage context

### Primary initial user

A technically capable Windows user who wants a personal desktop assistant for everyday work, programming, research, file operations, study and productivity. The initial implementation is optimised for one existing laptop, then generalised for public open-source users.

### Future users

Developers and power users who want a self-hosted desktop agent, want to add tools/skills, prefer local models, or want continuity across applications and projects.

### Target device context

The current target laptop has been described as:

- Intel 13th-generation Core i7.
- NVIDIA RTX 5050 with 8 GB VRAM.
- 24 GB DDR5 RAM.
- 1 TB SSD.
- Windows 11, 1920×1080 display at 144 Hz (historical user-provided configuration).

These are development constraints for the first implementation, not universal minimum system requirements. Real CPU, GPU, RAM and latency baselines must be measured.

## 4. Goals

1. Provide a polished, lightweight desktop shell with a minimal floating orb.
2. Support conversational interaction with local Qwen through Ollama.
3. Support voice activation, local speech recognition and local speech generation.
4. Execute permissioned desktop and file operations through typed tools.
5. Support multi-step tasks with visible progress, cancellation, bounded retries and verification.
6. Preserve useful working context through Context Capsules.
7. Build a structured model of the user's digital workspace with explicit exclusions and retention controls.
8. Learn and reuse workflows through an inspectable Skill Library.
9. Provide local memory with inspection, correction, export and deletion controls.
10. Support optional cloud model adapters without making them mandatory or enabling paid usage automatically.
11. Establish a maintainable open-source architecture suitable for external contributors.
12. Deliver a usable first release for ₹0 additional project spend.

## 5. Non-goals for the first release

The following are not first-release requirements:

- Replacing Windows, acting as a full operating-system shell or controlling every application.
- Unrestricted shell access or arbitrary execution of model-generated commands.
- Continuous recording of screen, webcam or microphone.
- Perfect restoration of every application's internal state.
- A public skill marketplace, plugin store or hosted account system.
- A required cloud backend, hosted database or user account service.
- Paid cloud inference, paid APIs or subscriptions.
- Mandatory Microsoft Store distribution or paid code-signing certificate.
- Fully autonomous sending of emails/messages, purchases, financial actions or submission of external forms.
- Cross-platform parity at launch. Windows is first; other operating systems must be enabled by adapters, not by delaying the initial release.
- Training a new foundation model. NOVA integrates existing models.

## 6. Product experience

### 6.1 Presence and activation

- Idle state: small floating orb with minimal visual footprint.
- Listening: clear microphone/listening indicator and subtle animation.
- Thinking: restrained processing state.
- Working: current task name and progress become visible.
- Speaking: audio activity indicator and stop control.
- Approval required: concise approval card with action, target, scope and consequences.
- Error/blocked: clear explanation and available recovery options.

Activation methods:

1. Custom “Hey NOVA” wake phrase, using local detection.
2. Global keyboard shortcut.
3. Laptop Copilot key, initially through a supported remapping/global-shortcut path.
4. Dashboard/manual activation.

Native Windows Copilot hardware-key provider registration is a later phase because Windows requires a packaged and signed provider. It must not be treated as guaranteed within the zero-cost target. The shortcut path remains the fallback.

### 6.2 Interaction modes

- **Ask:** questions, explanations, summaries and conversational assistance.
- **Operator:** multi-step objectives executed through permissioned tools.
- **Ambient:** quiet background presence, local wake-word detection, permitted workspace context and important notifications.

### 6.3 Dashboard

Primary dashboard sections:

- **Overview:** NOVA status, current project/session, recent activity and service health.
- **Tasks:** active, queued, completed, failed and cancelled tasks; progress and action receipts.
- **Memory:** inspect, correct, pin, export and delete stored memories; view sources and confidence.
- **Skills:** browse, test, enable, disable, edit, export and import reviewed skills.

Settings, model configuration, plugin management, diagnostics, permissions and audit history are secondary screens/settings areas and do not need to occupy the primary navigation in v0.1.

### 6.4 Voice behaviour

- Natural, calm English voice.
- Adaptive verbosity: short status for simple operations; detailed reasoning summaries for complex operations.
- User can interrupt speech.
- Local wake-word detection only while ambient listening is enabled.
- Audio captured for a request is discarded after transcription by default. Storing recordings requires a separate explicit setting.
- No raw microphone audio is sent to cloud providers.

## 7. Functional requirements

Priority key: **P0** = required for first usable release; **P1** = next major capability; **P2** = later capability.

### 7.1 Desktop shell and lifecycle

| ID | Priority | Requirement |
|---|---|---|
| FR-SHELL-01 | P0 | NOVA launches as a Windows desktop application and can run in the system tray. |
| FR-SHELL-02 | P0 | NOVA displays a floating orb and can expand into a compact interaction panel. |
| FR-SHELL-03 | P0 | NOVA supports a configurable global shortcut. |
| FR-SHELL-04 | P0 | NOVA can start with Windows when the user enables the option. |
| FR-SHELL-05 | P0 | NOVA can start, monitor, and stop its Python intelligence service. |
| FR-SHELL-06 | P0 | NOVA reports missing/unavailable local services without pretending they are operational. |
| FR-SHELL-07 | P1 | NOVA supports native Copilot-key provider registration if packaging/signing and budget constraints permit. |
| FR-SHELL-08 | P1 | OS-specific integration is hidden behind adapters to enable future Linux/macOS work. |

### 7.2 Conversation and model integration

| ID | Priority | Requirement |
|---|---|---|
| FR-AI-01 | P0 | NOVA communicates with Ollama through a model-provider adapter. |
| FR-AI-02 | P0 | The initial configured local model is `qwen3.5:9b`, subject to runtime validation. |
| FR-AI-03 | P0 | Model requests support streaming where the provider supports it. |
| FR-AI-04 | P0 | Conversation context is managed by NOVA, not delegated solely to transient model context. |
| FR-AI-05 | P0 | NOVA validates model tool calls against registered tool schemas before execution. |
| FR-AI-06 | P0 | NOVA can detect provider/model unavailability and explain the failure. |
| FR-AI-07 | P1 | Other local and cloud providers can be added through adapters. |
| FR-AI-08 | P1 | The router can use task complexity, privacy class, availability and configured budget to select a model. |
| FR-AI-09 | P1 | Paid cloud calls require explicit enablement/approval and a visible cost guard. |

### 7.3 Voice

| ID | Priority | Requirement |
|---|---|---|
| FR-VOICE-01 | P0 | Local wake-word detection supports the custom “Hey NOVA” phrase after model validation. |
| FR-VOICE-02 | P0 | Push-to-talk or keyboard activation works even if wake-word detection is unavailable. |
| FR-VOICE-03 | P0 | Speech recognition uses a local engine; faster-whisper CPU INT8 is the initial candidate. |
| FR-VOICE-04 | P0 | Speech output uses a local TTS engine; Kokoro ONNX is the initial candidate. |
| FR-VOICE-05 | P0 | The user can stop/cancel speech output immediately. |
| FR-VOICE-06 | P0 | Microphone state is visible whenever audio capture is active. |
| FR-VOICE-07 | P0 | Raw audio is not retained by default after request processing. |
| FR-VOICE-08 | P1 | Voice, speed and output device are configurable. |
| FR-VOICE-09 | P1 | Voice engines are replaceable through interfaces. |

### 7.4 Desktop and file operations

| ID | Priority | Requirement |
|---|---|---|
| FR-TOOL-01 | P0 | NOVA can open approved applications. |
| FR-TOOL-02 | P0 | NOVA can search approved folders for files by name and metadata. |
| FR-TOOL-03 | P0 | NOVA can read supported text/document formats in approved locations. |
| FR-TOOL-04 | P0 | NOVA can create and modify files within approved workspace roots. |
| FR-TOOL-05 | P0 | NOVA checks paths against allowed roots and rejects path traversal. |
| FR-TOOL-06 | P0 | NOVA can obtain basic system status (CPU, memory, disk, battery where supported). |
| FR-TOOL-07 | P1 | NOVA can use Windows UI Automation to inspect/interact with supported controls. |
| FR-TOOL-08 | P1 | NOVA can use Playwright for browser automation in supported workflows. |
| FR-TOOL-09 | P1 | NOVA can use screenshots for visual understanding on demand or when relevant to a task. |
| FR-TOOL-10 | P1 | Every tool operation produces a structured result and action record. |

### 7.5 Agent execution

| ID | Priority | Requirement |
|---|---|---|
| FR-AGENT-01 | P0 | NOVA converts user objectives into bounded execution plans. |
| FR-AGENT-02 | P0 | Each task has an ID, status, plan, progress, start/end time and result. |
| FR-AGENT-03 | P0 | Tasks support cancellation. |
| FR-AGENT-04 | P0 | Tools use typed input/output schemas and server-side validation. |
| FR-AGENT-05 | P0 | The permission policy is independent of model output. |
| FR-AGENT-06 | P0 | NOVA verifies important action results before reporting completion. |
| FR-AGENT-07 | P0 | Retries are bounded and idempotency is considered before repeating writes. |
| FR-AGENT-08 | P0 | The user can invoke an emergency stop that cancels active work and blocks new tool execution. |
| FR-AGENT-09 | P1 | NOVA can recover from safe transient failures without asking at every step. |
| FR-AGENT-10 | P1 | Long-running operations provide meaningful progress updates and checkpoints. |

### 7.6 Digital Workspace Twin

| ID | Priority | Requirement |
|---|---|---|
| FR-TWIN-01 | P1 | NOVA maintains an index of user-selected workspace roots and permitted application metadata. |
| FR-TWIN-02 | P1 | NOVA can identify the active project using application, path and recent task context. |
| FR-TWIN-03 | P1 | NOVA can maintain relationships among projects, repositories, documents, tasks and decisions. |
| FR-TWIN-04 | P1 | Visual screenshots are captured only on demand or when a task requires them; continuous screen recording is off by default. |
| FR-TWIN-05 | P1 | User can exclude apps, folders and file patterns from indexing. |
| FR-TWIN-06 | P1 | User can inspect and delete indexed workspace data. |
| FR-TWIN-07 | P2 | Semantic retrieval is added through a replaceable local embedding provider. |

### 7.7 Context Capsules

| ID | Priority | Requirement |
|---|---|---|
| FR-CAP-01 | P1 | User can save a capsule for the current project/work session. |
| FR-CAP-02 | P1 | A capsule records objective, progress, decisions, blockers, relevant references and next steps. |
| FR-CAP-03 | P1 | Capsule restoration supports configurable levels: context only, reopen supported resources, restore supported app/terminal state. |
| FR-CAP-04 | P1 | Restoration reports which items succeeded, were skipped or could not be restored. |
| FR-CAP-05 | P1 | Capsule data is versioned and can be edited/deleted by the user. |
| FR-CAP-06 | P2 | NOVA can suggest saving a capsule when a project session appears to be ending. |

### 7.8 Personal Skill Library

| ID | Priority | Requirement |
|---|---|---|
| FR-SKILL-01 | P1 | NOVA can define reusable skills with versioned manifests and typed parameters. |
| FR-SKILL-02 | P1 | User can explicitly teach a workflow or review an automation suggestion. |
| FR-SKILL-03 | P1 | Newly learned skills require user review before activation. |
| FR-SKILL-04 | P1 | Skills declare required tools, data access and permissions. |
| FR-SKILL-05 | P1 | Hybrid execution allows a deterministic workflow template to adapt within declared bounds. |
| FR-SKILL-06 | P1 | Skills can be tested, disabled, versioned, exported and imported. |
| FR-SKILL-07 | P2 | A community skill catalogue may be added after security and licensing design. |

### 7.9 Memory and dashboard

| ID | Priority | Requirement |
|---|---|---|
| FR-MEM-01 | P0 | NOVA stores conversation/task history locally. |
| FR-MEM-02 | P0 | User can inspect, correct, pin and delete persistent memories. |
| FR-MEM-03 | P0 | Memory has provenance/source information and confidence where applicable. |
| FR-MEM-04 | P0 | Sensitive information is not automatically promoted to long-term memory. |
| FR-MEM-05 | P1 | Adaptive memory can propose or store low-risk useful facts according to user settings. |
| FR-MEM-06 | P1 | The user can disable adaptive memory or use a non-retained/private session. |
| FR-MEM-07 | P0 | Dashboard shows overview, tasks, memory and skills. |
| FR-MEM-08 | P1 | Activity history shows meaningful actions and outcomes without storing secrets. |

### 7.10 Plugins and cloud

| ID | Priority | Requirement |
|---|---|---|
| FR-EXT-01 | P1 | Built-in tools use a common registry and schema. |
| FR-EXT-02 | P1 | Third-party extensions run in separate processes by default. |
| FR-EXT-03 | P1 | Plugins declare permissions and metadata before installation/activation. |
| FR-EXT-04 | P1 | Untrusted plugins do not receive unrestricted filesystem, network or process access. |
| FR-EXT-05 | P1 | Cloud provider adapters are optional and disabled by default. |
| FR-EXT-06 | P1 | Cloud requests carry only relevant, filtered context. |
| FR-EXT-07 | P1 | Paid API usage requires explicit user enablement and cost disclosure. |

## 8. Permission model

NOVA is autonomous within approved workspaces, not unrestricted across the operating system.

### Default policy matrix

| Action class | Default behaviour |
|---|---|
| Read/search inside approved workspace | Allow and log |
| Open an approved application | Allow and log |
| Create/edit files inside approved workspace | Allow within configured policy; preserve recoverable changes for risky writes |
| Run an approved project test/build command | Allow only through registered tool/command profiles |
| Execute arbitrary shell command | Deny by default; require explicit approval and show exact command/cwd |
| Read outside approved workspace | Ask or deny according to configured scope |
| Write outside approved workspace | Require approval |
| Bulk delete, overwrite critical data or modify system settings | Require explicit approval; provide preview and recovery plan where possible |
| Install software/dependencies globally | Require approval |
| Send email/message, submit a form or make a purchase | Require explicit approval immediately before external side effect |
| Access credentials/secrets | Deny by default; never expose to model context |
| Paid cloud call | Disabled by default; explicit approval and cost check required |

The model cannot grant itself permissions. Permission checks must happen in trusted application code immediately before the side effect.

## 9. Privacy and data retention

- No continuous microphone recording.
- No continuous screen recording.
- Local wake-word processing while enabled.
- Local STT and TTS in the default configuration.
- Workspace indexing is visible, configurable and cancellable.
- User can exclude sensitive folders and applications.
- Raw audio and screenshots are temporary unless the user explicitly saves them.
- Persistent memory is inspectable and deletable.
- Secrets and API keys are excluded from indexes, prompts, logs and cloud context.
- Cloud requests use minimum necessary context and are disabled until configured.
- Database and sensitive backups are encrypted at rest.
- Diagnostic logs redact file contents, tokens and personal data.

## 10. Budget and licensing constraints

### 10.1 Budget

- Target total additional spend: ₹0.
- Absolute cumulative ceiling: ₹2,000, unless the owner explicitly makes a new decision.
- No paid hosting, domain, paid API, subscription, hardware or certificate is a core dependency.
- Cloud inference remains disabled by default. A free quota must not be assumed permanent or guaranteed.
- Do not trigger a billable provider call without explicit user approval.
- Use public GitHub repositories and public-repository CI where appropriate; verify current plan limits before relying on a hosted feature.

### 10.2 Licensing

- NOVA-owned code: Apache 2.0.
- Maintain a dependency and asset inventory.
- Verify model weights, TTS voice packs, wake-word models, datasets, fonts and icons separately from source-code licences.
- Do not bundle a model or voice asset merely because its inference package is open-source.
- Preserve attribution, notices and source licences.
- Do not make commercial-use claims for assets whose licences have not been verified.

## 11. Non-functional requirements

| ID | Requirement |
|---|---|
| NFR-01 | NOVA must remain usable when no cloud provider is configured. |
| NFR-02 | The idle desktop shell should be lightweight; memory and CPU budgets must be measured in M0 and enforced by regression benchmarks. |
| NFR-03 | Wake-word detection and idle monitoring must not continuously invoke Qwen. |
| NFR-04 | UI must remain responsive while the Python service or model is busy. |
| NFR-05 | IPC messages must be versioned, validated and bounded in size. |
| NFR-06 | The Python service must not expose an unauthenticated network listener by default. |
| NFR-07 | The application must recover gracefully from an Ollama, TTS, STT or automation service failure. |
| NFR-08 | Data migrations must be versioned and recoverable. |
| NFR-09 | All user-visible task completion claims must be supported by execution evidence. |
| NFR-10 | Essential features must have tests; permission and privacy logic must have dedicated negative tests. |
| NFR-11 | Platform-specific operations must be abstracted behind interfaces. |
| NFR-12 | The install and first-run flow must not require paid accounts or subscriptions. |

Performance targets are not yet fixed. M0 must measure startup time, idle RAM/CPU, wake detection latency, STT latency, first-token latency, TTS generation rate and end-to-end response time. Targets should be chosen from measured baselines, not invented.

## 12. Success measures

Initial release success is measured by whether a new user can:

1. Install and launch NOVA without a paid service.
2. Detect the local Ollama installation and configured Qwen model.
3. Start a text conversation and receive a verified model response.
4. Activate NOVA through a keyboard shortcut.
5. Complete a safe file/application task inside an approved workspace.
6. See the action plan, progress and final result.
7. Cancel an in-progress task.
8. Inspect an action history record.
9. Use local speech recognition and TTS when dependencies are installed.
10. Disable microphone listening and cloud connectivity.

For later milestones, measure capsule restoration success, workspace project-detection accuracy, skill reuse success, plugin isolation tests, and the rate of false wake-word activations.

## 13. Risks and mitigations

| Risk | Mitigation |
|---|---|
| 9B model sometimes emits malformed or unsafe tool calls | Strict schemas, allowlisted tools, model benchmark, policy enforcement outside model |
| Qwen/Ollama version mismatch | M0 health and capability tests; no automatic upgrade |
| CPU transcription competes with other work | Benchmark model sizes and thread counts; configurable STT profile |
| Wake-word model false activations | Local evaluation corpus, confidence thresholds, cooldown and push-to-talk fallback |
| Custom wake model licence uncertainty | Separate code/model/data licence audit before redistribution |
| Tauri/Python packaging complexity | Prove sidecar lifecycle and clean-machine install before feature expansion |
| SQLCipher Python binding instability | M0 binding spike; do not weaken encryption silently |
| Native Copilot key requires signed package | Shortcut fallback; defer provider registration; no paid certificate |
| Workspace observation becomes intrusive | Explicit exclusions, event-based indexing, on-demand visuals and visible status |
| Plugin supply-chain risk | Isolated process, permission manifest, review, signing/checksum and kill switch |
| Cloud costs | Disabled by default, hard user-configured budget cap and explicit approval |
| Scope becomes too large | Milestones and P0/P1/P2 requirements; defer marketplace and advanced restore |

## 14. Release scope

### v0.1 — First usable local operator

- Tauri desktop shell and minimal floating orb.
- React/TypeScript compact interaction UI.
- Python sidecar and versioned IPC.
- Ollama connectivity and Qwen conversation.
- Configurable model adapter.
- Global shortcut; basic system tray and startup option.
- Basic tools: open application, search approved files, read/write selected text files, system status.
- Task state/progress/cancel and action history.
- Permission broker and emergency stop.
- Basic local memory.
- Local STT/TTS integration behind interfaces; wake-word feature gated on validation.
- Windows installer build (unsigned is acceptable for early tests).

### v0.2 — Voice and work continuity

- Hey NOVA wake-word model and evaluation.
- Faster-whisper CPU profile and Kokoro voice profile.
- Context Capsules: create, inspect and restore supported resources.
- Project-aware memory and workspace detection.
- Expanded Windows UI Automation and browser Playwright tools.

### v0.3 — Workspace intelligence and skills

- Workspace Twin indexing and graph relationships.
- Skill authoring, versioning, review and hybrid execution.
- Adaptive memory suggestions.
- Proactive notifications and safe workflow recovery.

### v0.4+ — Ecosystem and advanced features

- Isolated plugin SDK.
- Optional cloud model routing.
- Skill export/import and public community catalogue proposal.
- Native Copilot-key provider integration if signing/packaging is feasible within budget.
- Linux/macOS OS adapters.

## 15. Open questions

The following are implementation validation tasks, not reasons to block the PRD:

- Exact Ollama model metadata and tool/vision capability of `qwen3.5:9b` on the installed version.
- Minimum supported Windows 11 build.
- SQLCipher Python binding and FTS5 packaging.
- Specific faster-whisper and Kokoro model/voice revisions.
- Custom wake-word model quality and redistribution rights.
- Python sidecar packaging approach and installer size.
- Native Copilot-key support under the zero-cost distribution requirement.

## 16. External references

Official or upstream references consulted during specification preparation. Re-check versions and licences before implementation or redistribution.

- [Ollama Qwen3.5 library](https://ollama.com/library/qwen3.5) — current model family and Ollama integration examples.
- [Ollama API documentation](https://github.com/ollama/ollama/blob/main/docs/api.md) — chat API, tool calling, structured outputs and `keep_alive`.
- [Qwen3.5-9B model card](https://huggingface.co/Qwen/Qwen3.5-9B) — model-specific capability and usage notes.
- [Tauri sidecars](https://v2.tauri.app/develop/sidecar/) — bundling and launching external binaries.
- [Tauri Windows installer](https://tauri.app/distribute/windows-installer/) — MSI/NSIS packaging.
- [Tauri Windows code signing](https://tauri.app/distribute/sign/windows/) — signing and SmartScreen considerations.
- [Microsoft Copilot hardware-key provider](https://learn.microsoft.com/en-us/windows/apps/develop/windows-integration/microsoft-copilot-key-provider) — package registration and signing requirements.
- [faster-whisper](https://github.com/SYSTRAN/faster-whisper) — CTranslate2 Whisper implementation and quantization options.
- [openWakeWord](https://github.com/dscripka/openWakeWord) — wake-word detection and custom training resources.
- [Kokoro ONNX model/asset licence inventory example](https://github.com/buchwandler/kokoro-onnx-models/blob/main/MODEL_LICENSES.md) — demonstrates why code and voice/model asset licences must be checked separately.
- [SQLCipher Community Edition licence](https://github.com/sqlcipher/sqlcipher/blob/master/LICENSE) — source/binary attribution requirements.
- [GitHub pricing](https://github.com/pricing) and [GitHub Actions runner billing](https://docs.github.com/en/billing/concepts/product-billing/github-actions) — verify free-tier limits before depending on hosted CI.

---

**End of PRD.** Changes to scope or acceptance criteria should be recorded in the decision register and reviewed against the architecture and implementation blueprint.
