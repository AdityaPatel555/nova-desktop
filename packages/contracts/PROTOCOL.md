# NOVA Local IPC Protocol Specification (v1.1)

**Version:** `1.1` (backward-compatible with `1.0`; `MAJOR = 1`)  
**Transport:** Newline-delimited JSON (NDJSON) over supervised `stdin` / `stdout`  
**Log stream:** `stderr` only (never emit logs to `stdout`)

## 1. Framing and Limits

- Encoding: UTF-8, single-line JSON object per message, terminated by `\n`.
- `MAX_MESSAGE_BYTES`: `1_048_576` (1 MiB per NDJSON line).
- `protocol_version`: Mandatory `"MAJOR.MINOR"` string (`"1.1"`). Unknown major versions fail safely with `UNSUPPORTED_PROTOCOL_VERSION`.
- Request correlation: Every request includes a unique `id`. Every response or error echoes the originating `id`.
- Streaming sessions: `conversation.submit` returns immediately with `{ accepted: true, session_id, ... }` so `stdin` remains responsive to concurrent `conversation.cancel`, `system.health`, or `system.shutdown` requests while Qwen generates tokens.

## 2. Standard Error Codes

- M1 codes: `PARSE_ERROR`, `MESSAGE_TOO_LARGE`, `INVALID_REQUEST`, `UNSUPPORTED_PROTOCOL_VERSION`, `METHOD_NOT_FOUND`, `INVALID_PARAMS`, `INTERNAL_ERROR`, `SHUTTING_DOWN`, `CANCELLED`.
- M2 codes:
  - `OLLAMA_UNREACHABLE`: Local Ollama HTTP server is not reachable.
  - `MODEL_NOT_FOUND`: Configured Ollama model tag is not installed locally.
  - `GENERATION_TIMEOUT`: Ollama request exceeded configured timeout.
  - `STREAM_INTERRUPTED`: Ollama stream ended prematurely before `done: true`.
  - `OLLAMA_MALFORMED_RESPONSE`: Ollama returned invalid JSON or unexpected chunk shape.
  - `CONVERSATION_NOT_FOUND`: Requested conversation ID does not exist.
  - `CONVERSATION_BUSY`: A generation session is already active for the conversation.
  - `DATABASE_UNAVAILABLE`: Encrypted database failed to open or migrate.
  - `ENCRYPTION_KEY_ERROR`: DPAPI key retrieval/decryption or SQLCipher `PRAGMA key` verification failed.
- M3 codes:
  - `TOOL_NOT_FOUND`: Requested tool is not registered in NOVA's typed tool registry.
  - `TOOL_VALIDATION_ERROR`: Model-proposed or caller arguments failed schema validation.
  - `PERMISSION_DENIED`: Host Permission Broker or Python policy denied execution.
  - `WORKSPACE_BOUNDARY_ERROR`: Target path falls outside approved workspace roots or violates traversal/symlink/reparse safety.
  - `TASK_NOT_FOUND`: Requested agent task ID does not exist.
  - `TASK_BUSY`: Maximum concurrent autonomous task capacity reached or task already active.
  - `EMERGENCY_STOP_ACTIVE`: Emergency stop is active; new tool/task executions are blocked until cleared.
  - `BUDGET_EXCEEDED`: Agent exceeded configured step, tool-call, retry, planning, output, or runtime budget.
  - `APPROVAL_REJECTED`: Required user approval was rejected or cancelled.

## 3. M1 + M2 Methods

### Core Lifecycle (M1)
- `system.handshake`
- `system.health` (alias `service.health`)
- `agent.echo`
- `system.shutdown` (alias `service.shutdown`)

### Conversational & Model Settings (M2)
- `conversation.list`: List saved conversations ordered by `updated_at DESC`, with optional `search` query (uses FTS5 + title match).
- `conversation.create`: Create a new conversation with optional title, model, and thinking preference.
- `conversation.get`: Fetch conversation metadata and full persisted message history.
- `conversation.rename`: Rename an existing conversation.
- `conversation.delete`: Delete a conversation and cascade-remove its messages and FTS5 entries.
- `conversation.submit`: Persist the user turn, create a streaming assistant message record, start background Ollama streaming with a unique `session_id`, and return immediately.
- `conversation.cancel`: Cancel an active streaming session by `session_id` (or `conversation_id`), closing the Ollama connection immediately and preserving partial content as `cancelled`.
- `settings.get`: Return persisted `model_preferences` and current Ollama status.
- `settings.update`: Validate and persist updated model preferences (model, host, context_length, keep_alive, temperature, thinking_enabled, system_prompt).
- `models.inspect`: Query Ollama `/api/tags` and `/api/show` for installed models and model capabilities (`thinking`, `tools`, `vision`, `context_length`, `quantization_level`).

### Autonomous Agent & Tool Execution (M3)
- `agent.submit`: Create a persisted agent task with objective and budget configuration, start bounded planning/execution in a background worker, and return `{ accepted, task }` immediately.
- `agent.cancel`: Cancel a running or approval-waiting agent task (`task_id`) immediately.
- `agent.get`: Fetch full task record, steps, tool invocations, approval requests, and audit events.
- `agent.list`: List persisted agent tasks ordered by newest first.
- `agent.authorize`: Host Permission Broker decision (`allow` or `deny`, reason, decided_by) resolving an active `agent.authorization_requested` gate.
- `agent.emergency_stop`: Immediately engage or clear emergency stop (`active: bool`), cancelling active tasks when engaged and blocking new tool calls until cleared.
- `tools.list`: Return registered M3 tool schemas, permission categories, risk levels, reversibility, timeouts, and versions.
- `workspace.sync_roots`: Host-authoritative synchronization of approved workspace root paths (`roots: string[]`). Never callable directly by models.
- `workspace.get_roots`: Return currently active canonical approved workspace roots.

### Local Voice Interaction & Speech (M4)
- `voice.devices.list`: Enumerate available Windows input and output audio devices (`inputs`, `outputs`).
- `voice.input.configure`: Persist voice/microphone opt-in, input device selection, STT model (`tiny.en`/`base.en`/`small.en`/`base`/`small`), language, VAD silence duration, and recording ceiling.
- `voice.output.configure`: Persist output audio device, Kokoro TTS voice, speaking speed (`0.5–2.0`), and auto-speak preference.
- `voice.recording.start`: Start single-owner bounded microphone capture (`push_to_talk` / `utterance`) when enabled by user.
- `voice.recording.stop`: Stop active capture and run local faster-whisper transcription (optionally submitting transcript into M2 chat / M3 agent).
- `voice.recording.cancel`: Abort capture and wipe temporary audio buffer immediately.
- `voice.transcription.cancel`: Cancel active local STT transcription.
- `voice.speech.speak`: Synthesize and play user-facing response text locally via Kokoro ONNX chunked playback (never thinking traces or raw tool JSON).
- `voice.speech.stop`: Immediately stop active speaker playback, cancel pending TTS chunks, and clear queued audio.
- `voice.wake_word.configure`: Configure local wake-word listening (requires explicit microphone opt-in and verified local custom model).
- `voice.status.get`: Return current voice state machine state, microphone indicator status, preferences, license inventory, and wake-word availability.
- `voice.audio.test`: Run bounded local microphone RMS check or speaker test chime without persisting audio.

## 4. M1 + M2 + M3 Events

- M1 events: `service.ready`, `service.health_changed`, `service.shutting_down`, `agent.event`.
- M2 streaming events (all include `session_id`, `conversation_id`, `message_id`):
  - `conversation.started`: Generation initiated (`model`, `thinking_enabled`).
  - `conversation.delta`: Progressive chunk (`delta`, `phase: "reasoning" | "responding"`, `chunk_index`). Raw model `thinking` text is NEVER transmitted in `delta` or stored; when `phase == "reasoning"`, `delta` is `""`.
  - `conversation.completed`: Generation succeeded (`content`, `status: "completed"`, token counts and timing metadata when provided by Ollama).
  - `conversation.cancelled`: Generation stopped by user/shutdown (`partial_content`, `status: "cancelled"`).
  - `conversation.failed`: Generation failed or stream interrupted (`partial_content`, `status: "failed" | "incomplete"`, `error_code`, `error_message`, `retryable`).
- M3 agent execution events (all include `task_id` and JSON Schema see `json-schema/m3-agent.schema.json`):
  - `task.created`: Task persisted in `queued` state.
  - `task.plan_ready`: Bounded execution plan steps created (`plan`, `rationale`).
  - `task.progress`: Task state or step/tool status transition (`status`, `step_count`, `tool_call_count`, `current_step`, `tool_invocation`).
  - `agent.authorization_requested`: Python proposes a validated tool invocation (`invocation_id`, `tool_name`, `sanitized_args`, `category`, `risk_level`, `reversible`, `target_resource`, optional `reason` and `execution_details`) for Rust Host Permission Broker evaluation.
  - `agent.permission_denied`: Host Permission Broker immediately denied an unauthorized operation (`task_id`, `invocation_id`, `tool_name`, `reason`).
  - `task.awaiting_approval`: Rust Permission Broker deferred an operation for explicit user approval (`invocation_id`, `tool_name`, `target_resource`, `reason`, `risk_level`, `reversible`, optional `execution_details`).
  - `task.completed`: Task verified and completed (`summary`, `verification_status`, `verification_summary`).
  - `task.failed`: Task terminated due to error, budget, or verification failure (`error_code`, `error_message`).
  - `task.cancelled`: Task cancelled by user, approval rejection, or emergency stop.
  - `agent.emergency_stopped`: Emergency stop state changed (`active`, `cancelled_tasks`).
- M4 voice execution events (JSON Schema in `json-schema/m4-voice.schema.json`, zero raw audio bytes over NDJSON):
  - `voice.state.changed`: Voice state machine & microphone indicator transition (`state`, `previous_state`, `microphone_status`, `epoch`, `reason`).
  - `voice.devices.updated`: Updated audio input/output device list.
  - `voice.recording.started` / `voice.recording.stopped`: Capture session start/end (`recording_id`, `duration_ms`, `sample_count`).
  - `voice.transcription.partial` / `voice.transcription.completed` / `voice.transcription.failed`: Local faster-whisper transcription progress and final result.
  - `voice.speech.started` / `voice.speech.chunk` / `voice.speech.completed` / `voice.speech.cancelled`: Kokoro ONNX speech generation and playback lifecycle.
  - `voice.error`: Structured recoverable voice hardware or engine error (`error_code`, `message`, `recoverable`).
