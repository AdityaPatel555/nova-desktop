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

## 4. M1 + M2 Events

- M1 events: `service.ready`, `service.health_changed`, `service.shutting_down`, `agent.event`.
- M2 streaming events (all include `session_id`, `conversation_id`, `message_id`):
  - `conversation.started`: Generation initiated (`model`, `thinking_enabled`).
  - `conversation.delta`: Progressive chunk (`delta`, `phase: "reasoning" | "responding"`, `chunk_index`). Raw model `thinking` text is NEVER transmitted in `delta` or stored; when `phase == "reasoning"`, `delta` is `""`.
  - `conversation.completed`: Generation succeeded (`content`, `status: "completed"`, token counts and timing metadata when provided by Ollama).
  - `conversation.cancelled`: Generation stopped by user/shutdown (`partial_content`, `status: "cancelled"`).
  - `conversation.failed`: Generation failed or stream interrupted (`partial_content`, `status: "failed" | "incomplete"`, `error_code`, `error_message`, `retryable`).
