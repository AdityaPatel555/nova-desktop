# NOVA — Decision Register

**Version:** 0.1  
**Date:** 2 December 2026

This register records the decisions made during discovery. Accepted decisions are the baseline. Proposed defaults and validation gates must not be represented as tested facts.

## A. Product decisions

| ID | Area | Decision | Status |
|---|---|---|---|
| D-001 | Product | Open-source personal AI desktop operator, initially developed for one Windows laptop but designed for future public use | Accepted |
| D-002 | Name | NOVA | Accepted working name; trademark/domain availability not checked |
| D-003 | Personality | Quiet by default; communicates when asked, when useful, or when attention is required | Accepted |
| D-004 | Autonomy | Autonomous inside user-approved workspaces; elevated/sensitive actions require approval | Accepted |
| D-005 | Privacy | Local-first, optional cloud model adapters | Accepted |
| D-006 | Language | English for initial release | Accepted |
| D-007 | Signature system | Combined Digital Workspace Twin + Context Capsules + Personal Skill Library | Accepted |
| D-008 | First-release focus | Balanced general-purpose desktop operator | Accepted |
| D-009 | Learning | Adaptive; detect repeated workflows and suggest skills; approval before saving/activating learned automation | Accepted |
| D-010 | Failure recovery | Investigate, retry safe operations and recover autonomously within limits; ask when blocked or policy requires it | Accepted |
| D-011 | Proactivity | Important alerts plus useful suggestions; avoid noisy or intrusive behaviour | Accepted |

## B. UX decisions

| ID | Area | Decision | Status |
|---|---|---|---|
| U-001 | Visual direction | Minimal | Accepted |
| U-002 | Idle presence | Small floating orb | Accepted |
| U-003 | Activated UI | Hybrid: compact for quick voice requests, expanded workspace for complex tasks | Accepted |
| U-004 | Voice | Natural, calm voice; selectable voice assets may be added later | Accepted |
| U-005 | Verbosity | Adaptive: brief for simple requests, detailed for complex tasks | Accepted |
| U-006 | Wake phrase | “Hey NOVA” | Accepted; custom model validation required |
| U-007 | Idle microphone | Local wake-word detection; no background audio retention by default | Accepted |
| U-008 | Notifications | Windows notifications plus subtle in-app task status | Accepted |
| U-009 | Dashboard | Overview, tasks, memory and skills as primary sections | Accepted |

## C. Architecture decisions

| ID | Area | Decision | Status |
|---|---|---|---|
| A-001 | Platform | Windows 11 first; OS-specific boundaries should allow Linux/macOS adapters later | Accepted |
| A-002 | Desktop shell | Tauri 2 | Accepted |
| A-003 | Systems layer | Rust | Accepted |
| A-004 | Frontend | React + TypeScript; Vite is the proposed build tool | Accepted / proposed detail |
| A-005 | Styling | Tailwind CSS; use component primitives selectively | Proposed default |
| A-006 | Intelligence runtime | Separate Python process supervised by Tauri/Rust | Accepted |
| A-007 | IPC | Versioned, structured local IPC; newline-delimited JSON-RPC over stdio is the initial proposed transport | Proposed default; validate in M0 |
| A-008 | Model runtime | Ollama through a provider adapter | Accepted |
| A-009 | Primary model | `qwen3.5:9b` (9.0B, Q4_K_M, Qwen35 architecture) via Ollama | Metadata inspected; single-call tool generation and one mock tool-result/final-response round-trip passed; multi-tool loop, vision and performance benchmarks pending |
| A-010 | Model retention | Balanced; configurable idle unloading via Ollama `keep_alive` | Accepted |
| A-011 | Model routing | Provider-independent adapters; local-first | Accepted |
| A-012 | Cloud use | Future optional escalation; filtered context; paid use disabled by default and explicit approval required | Accepted with budget constraint |
| A-013 | Speech recognition | faster-whisper, CPU INT8 as starting candidate | Accepted candidate; benchmark required |
| A-014 | Speech synthesis | Kokoro ONNX as starting candidate | Accepted candidate; model/voice asset licence and quality check required |
| A-015 | Wake word | Custom “Hey NOVA” model using openWakeWord tooling as starting candidate | Accepted candidate; training, false-trigger and licence validation required |
| A-016 | Automation | Layered: application APIs/Windows APIs, UI Automation, browser DOM, accessibility tree, visual fallback | Accepted |
| A-017 | Visual awareness | On-demand or task-relevant screenshots; no continuous screen recording by default | Accepted |
| A-018 | Database | SQLite-compatible encrypted database; SQLCipher is the preferred candidate | Accepted direction; Python binding/FTS5 build validation required |
| A-019 | Search | FTS/keyword initially; semantic embeddings later | Accepted |
| A-020 | Encryption | Encrypt personal data at rest; protect key with Windows DPAPI initially | Accepted direction; implementation validation required |
| A-021 | Plugins | Hybrid built-in Python tools plus isolated third-party plugin processes | Accepted |
| A-022 | Skill sharing | Export/import only after review; marketplace is future scope | Accepted |
| A-023 | Copilot key | Shortcut first; native hardware-key-provider registration later if packaging/signing constraints permit | Accepted phased plan |
| A-024 | Distribution | Windows installer; unsigned public builds may show trust warnings | Accepted with caveat |
| A-025 | Licence | Apache 2.0 for NOVA's own code; third-party/model/voice assets retain their own licences | Accepted |
| A-026 | Repository | New dedicated `nova-desktop` repository | Accepted |

## D. Budget and resource constraints

| ID | Constraint | Rule |
|---|---|---|
| B-001 | Target spend | ₹0 additional spend |
| B-002 | Absolute ceiling | ₹2,000 cumulative project spend; never exceed without a new explicit owner decision |
| B-003 | Cloud APIs | Disabled by default; no paid call without explicit approval and cost disclosure |
| B-004 | Hosting | No paid VPS, domain, database hosting or mandatory cloud service |
| B-005 | Signing | Do not purchase a code-signing certificate; accept unsigned-build caveats during early distribution |
| B-006 | Hardware | Use the existing laptop; do not require a hardware purchase |
| B-007 | Model assets | Reuse installed models; downloads require disk-space and licence checks and user consent |

Known laptop context from prior user-provided information: Intel 13th-generation Core i7, RTX 5050 with 8 GB VRAM, 24 GB DDR5 RAM and 1 TB SSD. Treat this as the current target machine, not a universal minimum requirement.

## E. Validation gates before dependent implementation

1. Inspect `ollama show qwen3.5:9b`; verify model details, model file/quantization, chat template, tool calling, image input and Ollama compatibility.
2. Test the installed Ollama CLI/API version. Do not upgrade automatically; recommend an upgrade only if the required Qwen capabilities are missing or broken.
3. Extend the Qwen tool-call suite to multiple sequential/parallel calls, bounded iteration, timeout/cancellation, argument validation and failure recovery.
4. Benchmark faster-whisper CPU INT8 with appropriate model sizes on the target laptop.
5. Test Kokoro ONNX latency, pronunciation quality, distribution terms and voice/model asset licences.
6. Train/evaluate a custom Hey NOVA wake-word model, recording false accepts and false rejects. Confirm training-data and model redistribution terms.
7. Select and test a maintained Python SQLCipher binding on Windows; verify FTS5 support and packaging. If the binding is not reliable, evaluate an alternative encrypted storage adapter before weakening the encryption requirement.
8. Prove Tauri sidecar lifecycle and IPC under startup, crash, shutdown and upgrade scenarios.
9. Prototype Copilot hardware-key registration. Microsoft documents that a provider must be packaged and signed; public trusted signing may conflict with the ₹0 target. Keep shortcut activation as the guaranteed fallback.
10. Audit all dependency, model, voice, dataset and plugin licences before redistribution.

## F. M0.1 validation results (2 December 2026)

The owner supplied PowerShell screenshots from the target Windows laptop. The following are observed results, not assumptions:

- `ollama list`: `qwen3.5:9b` installed (reported 6.6 GB); `gemma3:4b` also installed (reported 3.3 GB).
- `ollama --version`: `0.40.19`. Do not recommend an upgrade solely because a newer version may exist; first establish a concrete compatibility need.
- `ollama show qwen3.5:9b`: architecture `qwen35`; parameters `9.0B`; quantization `Q4_K_M`; declared context length `262144`; embedding length `4096`; capabilities include completion, vision, tools and thinking; projector architecture `clip` with approximately `456.01M` parameters; model manifest states minimum requirement `0.30.0`; model licence metadata says Apache License 2.0.
- Ollama `/api/chat` single tool-call test at `num_ctx=4096`, non-streaming, temperature `0`: **PASS**. The model returned `message.tool_calls[0].function.name = lookup_project` with `arguments.project_name = NOVA`. No function was executed; this validates tool-call generation only.
- `ollama ps` during the test reported `qwen3.5:9b`, `5.6 GB`, `100% GPU`, context `4096`, runner `llama.cpp`. Interpret `100% GPU` as model placement/offload, not GPU utilisation.
- The response included a `thinking` field. NOVA must not display or persist raw model reasoning; only user-facing responses, concise plans where appropriate, tool proposals and structured execution results may be exposed or stored.

**M0.1 outcome:** Qwen is a viable provisional primary model for NOVA's local tool-calling path. Do not treat the 262K advertised context as a practical laptop default. Keep 4096 as the initial benchmark configuration and measure memory, latency and task quality before increasing it.

**Still pending:** repeated/sequential/parallel tool calls; bounded iteration and recovery; structured-output validation; vision request through the installed runtime; thinking-mode comparison; latency and VRAM/RAM benchmarks under concurrent voice activity.

## G. M0.2 validation results (2 December 2026)

The owner supplied a screenshot of the round-trip smoke test. The screenshot demonstrates: expected tool call generated; `project_name=NOVA` argument; mock tool execution; tool result returned to Qwen; final user-facing response; and `tool_calls: null` on the final response. Functional single-tool round-trip: **PASS**. The script's PARTIAL label was a PowerShell 5.1 null-array counting defect, now corrected in the bundled script. See `M0.2-Qwen-Tool-Roundtrip.md`.

## H. Non-decisions (do not guess)

- The exact minimum Windows build for every integration.
- Exact Rust, Node, Python, Tauri, React and dependency versions.
- Exact SQLCipher Python binding.
- Exact Kokoro model/voice asset revision.
- Exact openWakeWord training recipe and distributable model licence.
- Exact model context length, quantization and actual inference performance on the target laptop.
- Exact free cloud provider availability or quota.
- Whether public native Copilot-key integration can be completed within the budget.

Resolve these through M0 research, prototypes and ADRs.
