# NOVA M1 — Desktop Foundation & Python Intelligence Service

You are working in the NOVA project workspace. This is an open-source, local-first AI desktop assistant. M1 builds only the desktop foundation and supervised Rust↔Python service connection. Do not implement the entire assistant yet.

## 0. Mandatory context-loading step

Before coding, read these files completely:

- `README.md`
- `docs/planning/01-NOVA-PRD.md`
- `docs/planning/02-NOVA-System-Architecture.md`
- `docs/planning/03-NOVA-Implementation-Blueprint.md`
- `docs/planning/DECISION-REGISTER.md`
- `docs/validation/M0.1-Qwen-Validation.md`
- `docs/validation/M0.2-Qwen-Tool-Roundtrip.md`
- `docs/validation/NOVA_M0.3_ENVIRONMENT_REPORT.md`

Treat the planning documents as the source of truth for product and architecture decisions. Treat validation reports as evidence of what was actually tested. If they conflict, do not silently choose: explain the conflict and propose a resolution. Do not reopen settled decisions without a concrete technical blocker.

First produce a brief implementation plan and identify any missing context. Then proceed with M1 without asking the user to repeat decisions already documented.

## 1. Hard constraints

- Target: Windows 11 first; keep OS-specific functionality behind adapters for future Linux/macOS support.
- Agreed stack: Tauri 2 + Rust + React + TypeScript + Python 3.13.14 + Ollama.
- Local model: `qwen3.5:9b`.
- Recommended repo path: `D:\dev\nova` (short path; avoid deeply nested paths due to an observed MSVC linker path issue).
- Budget target: ₹0. Do not purchase software, subscriptions, API credits, certificates, domains or hosting. No paid API calls. Do not enable paid cloud services. Ask for explicit permission before any expenditure; default spend is zero.
- Do not modify global Python packages, existing Ollama models, unrelated repositories, personal files or Windows security settings.
- Do not download another LLM model.
- Do not create destructive system automation in M1.

## 2. Initial workspace handling

The context pack may already be extracted at `D:\dev\nova` and opened as the Antigravity workspace. Inspect the current directory first.

- If this folder is already the intended project root, initialise Git here; do not create a nested `nova` directory.
- Preserve all supplied planning and validation documents.
- If opened from a separate context folder, create `D:\dev\nova` only if it does not already exist, then copy the planning/validation documents into the new repository while preserving their content and directory structure.
- Never overwrite an existing repository or user data.
- Check `git status` before making changes.

## 3. M1 scope

### A. Tauri desktop shell

Create a Tauri 2 + React + TypeScript application.

Implement:
- Minimal dark NOVA visual identity.
- Floating orb component and compact assistant panel.
- Orb states: idle, listening, thinking, working, speaking, error. Use simulated states in M1 where actual voice functions are not implemented.
- Dashboard navigation foundation for Overview, Tasks, Memory and Skills.
- Application lifecycle and system-tray foundation.
- Global shortcut foundation; native Copilot-key provider integration is deferred.
- Show/hide and focus behaviour.

Do not spend time polishing a complete production UI. Prioritise robust application structure and accessible state transitions.

### B. Rust host and supervisor

Implement:
- App startup and shutdown lifecycle.
- Start and supervise the Python intelligence process.
- Health monitoring and bounded restart policy.
- Typed Tauri commands/events.
- A versioned local IPC protocol.
- Safe process termination and no orphan processes.
- No arbitrary shell execution from frontend commands.

### C. Python intelligence service

Create an isolated Python package and project virtual environment. Use Python 3.13.14 unless a verified dependency incompatibility appears.

Implement:
- Application entry point.
- Pydantic request/response/event models.
- IPC input parser and dispatcher.
- Structured logs on stderr only.
- Health/handshake and echo methods.
- Graceful shutdown.
- Unit tests for validation and malformed messages.

Do not globally install packages.

### D. Rust↔Python IPC

Use a versioned JSON protocol over supervised stdin/stdout (or another mechanism only if the architecture document gives a stronger reason). Define:
- request, response, event and error envelopes;
- correlation IDs;
- protocol version and handshake;
- message-size limits;
- timeouts and cancellation semantics;
- stdout reserved exclusively for protocol messages;
- logs sent to stderr;
- safe malformed-message handling;
- graceful shutdown.

Initial methods:
- `system.health`
- `system.handshake`
- `agent.echo`

### E. Frontend integration

React must communicate with Python only through Rust/Tauri commands and events. It must not open its own connection to the Python subprocess.

Display:
- Python service status;
- handshake result;
- echo request/response;
- startup and crash errors;
- reconnect/restart state.

### F. Ollama preparation

Implement a Python-side health check against the local Ollama API. Verify whether `qwen3.5:9b` is present and report availability. Do not download models or enable cloud inference in M1.

## 4. Suggested repository structure

Respect the supplied architecture document. A sensible starting structure is:

- `apps/desktop/` — Tauri project.
- `apps/desktop/src/` — React frontend.
- `apps/desktop/src-tauri/` — Rust host/supervisor.
- `apps/intelligence/` — Python service.
- `packages/contracts/` — protocol schemas/specification.
- `docs/` — supplied planning/validation docs plus implementation docs.
- `scripts/` — development helpers.

Keep names and paths short enough to avoid the known MSVC linker path issue.

## 5. Testing and acceptance criteria

Run and record actual results for:

Frontend:
- TypeScript type check.
- Production build.
- Component tests for essential state transitions where practical.

Rust:
- `cargo fmt --check`.
- `cargo clippy` with appropriate warnings reviewed.
- `cargo check`.
- Rust unit tests.

Python:
- Pytest for IPC models, parser, dispatcher, health and shutdown logic.

Integration:
1. Tauri starts the Python process.
2. Handshake succeeds with matching protocol versions.
3. Rust sends `agent.echo`.
4. Python returns the correct response.
5. Frontend displays the response.
6. Ollama availability is reported correctly.
7. Python process termination is detected.
8. Bounded restart behaviour is tested.
9. Graceful shutdown leaves no orphan process.

A unit test of Rust and a separate unit test of Python do not count as an end-to-end integration test. Demonstrate the actual cross-process round-trip.

## 6. Git and documentation

- Initialise Git in the intended repository root if not already initialised.
- Preserve provided planning documents.
- Add appropriate `.gitignore` entries for virtual environments, node_modules, target, local databases, logs, secrets and build outputs.
- Never commit credentials, API keys, user-specific paths or local model files.
- Make logical conventional commits as work is completed. Do not claim a commit exists unless `git log` confirms it.
- Update README with setup and run instructions.
- Create `docs/M1_IMPLEMENTATION_REPORT.md` with implemented items, file list, exact commands/tests/results, build outputs, commits, known issues and deferred work.

## 7. Explicitly out of scope for M1

Do not implement:
- full Context Capsules;
- full Digital Workspace Twin;
- adaptive Skill Library;
- custom wake-word training;
- live microphone capture, Whisper or Kokoro inference;
- broad system automation;
- full browser agent;
- plugin marketplace;
- native Copilot-key provider/MSIX packaging.

These are later milestones. M1 should establish foundations that make them possible without prematurely implementing them.

## 8. Completion report

M1 is complete only if the desktop app launches and a real frontend → Rust → Python → Rust → frontend echo round-trip succeeds, with service health, crash handling and graceful shutdown tested. Report PASS, FAIL, BLOCKED and NOT TESTED separately. Do not mark incomplete tests as passed. Do not proceed to M2 automatically.
