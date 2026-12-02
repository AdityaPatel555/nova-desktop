# NOVA Local IPC Protocol Specification (v1.0)

**Version:** `1.0`  
**Transport:** Newline-delimited JSON (NDJSON) over supervised `stdin` / `stdout`  
**Log stream:** `stderr` only (never emit logs to `stdout`)

## 1. Framing and Limits

- Encoding: UTF-8, single-line JSON object per message, terminated by `\n`.
- `MAX_MESSAGE_BYTES`: `1_048_576` (1 MiB) per line on both reader and writer sides.
- `protocol_version`: Mandatory `"MAJOR.MINOR"` string (`"1.0"`).
  - Major version mismatch (`MAJOR != 1`) MUST fail safely with `UNSUPPORTED_PROTOCOL_VERSION`.
- Request correlation: Every request MUST include a non-empty `id` string (e.g. `req_<uuid>`). Every response or error MUST echo the exact originating `id`.
- Timeouts: Default request timeout in the Rust host is `10_000 ms`. Pending timed-out requests are evicted cleanly without blocking subsequent requests.
- Cancellation semantics: Requests or tasks cancelled by the host or user either fail immediately with `CANCELLED` or terminate cleanly during `system.shutdown`.

## 2. Envelope Types

1. **Request** (Host → Python):
   `{ "protocol_version": "1.0", "id": "req_...", "method": "...", "params": { ... } }`
2. **Response** (Python → Host):
   `{ "protocol_version": "1.0", "id": "req_...", "result": { ... } }`
3. **Error** (Python → Host):
   `{ "protocol_version": "1.0", "id": "req_..." | null, "error": { "code": "...", "message": "...", "retryable": false, "details": { ... } } }`
   (`id` is `null` only when the request JSON/envelope could not be parsed to extract an `id`.)
4. **Event** (Python → Host):
   `{ "protocol_version": "1.0", "event": "...", "sequence": 1, "correlation_id": null | "req_...", "payload": { ... } }`

## 3. Standard Error Codes

- `PARSE_ERROR`: Malformed UTF-8 or invalid JSON.
- `MESSAGE_TOO_LARGE`: Line exceeds `MAX_MESSAGE_BYTES`.
- `INVALID_REQUEST`: Envelope failed schema validation.
- `UNSUPPORTED_PROTOCOL_VERSION`: Major version incompatible with `"1.0"`.
- `METHOD_NOT_FOUND`: Unknown method name.
- `INVALID_PARAMS`: Method params failed Pydantic validation.
- `INTERNAL_ERROR`: Unhandled service failure (redacted).
- `SHUTTING_DOWN`: Request received after shutdown initiated.
- `CANCELLED`: Request cancelled before completion.

## 4. M1 Methods

- `system.handshake`: Negotiates protocol compatibility and returns runtime identity & supported methods.
- `system.health` (alias `service.health`): Returns Python service uptime/PID/status plus local Ollama connectivity & `qwen3.5:9b` availability.
- `agent.echo`: Echoes input text, optional metadata, and correlation info through the full IPC pipeline.
- `system.shutdown` (alias `service.shutdown`): Initiates graceful shutdown, emits `service.shutting_down`, and exits cleanly with code `0`.

## 5. M1 Events

- `service.ready`: Emitted immediately after startup before reading requests.
- `service.health_changed`: Emitted when observed health transitions.
- `service.shutting_down`: Emitted before clean loop termination.
- `agent.event`: Streaming/event notification (e.g. emitted during `agent.echo` when `emit_event: true`).
