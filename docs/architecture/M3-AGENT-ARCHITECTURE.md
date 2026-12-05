# NOVA M3 Agent Execution Architecture

**Scope:** Autonomous Agent State Machine, Tool Registry, Bounded Qwen Loop, and Verification (`apps/intelligence/nova/agent/`, `apps/intelligence/nova/tools/`, `apps/intelligence/nova/storage/agent_ledger.py`).

---

## 1. Task State Machine

```text
queued ─▶ planning ─▶ executing ◀──▶ awaiting_approval
   │          │           │                  │
   │          │           ▼                  │
   │          │       verifying ──▶ completed│
   │          │           │                  │
   ▼          ▼           ▼                  ▼
cancelled ◀───┴──────── failed ◀─────────────┘
```

- **States:** `queued`, `planning`, `awaiting_approval`, `executing`, `verifying`, `completed`, `failed`, `cancelled`.
- **Progress Events (`v1.1`):** `task.created`, `task.plan_ready`, `task.progress`, `agent.authorization_requested`, `task.awaiting_approval`, `agent.permission_denied`, `task.completed`, `task.failed`, `task.cancelled`, `agent.emergency_stopped`.
- **Orb Integration (`App.tsx`):** `planning` / `verifying` / `awaiting_approval` → `Thinking` (with `approval` indicator when waiting on user); `executing` → `Working`; unrecoverable errors → `Error`; terminal settled → `Idle`.

---

## 2. Bounded Budgets & Loop Safety

Configured via `AgentBudgetConfig`:

| Budget Control | Default | Allowed Range | Purpose |
|---|---|---|---|
| `max_steps` | `8` | `1–20` | Bounds plan step count |
| `max_tool_calls` | `12` | `1–32` | Bounds total tool invocations per task |
| `max_retries` | `1` | `0–3` | Bounds retries on idempotent timeouts (`idempotent == False` tools never retry automatically) |
| `max_runtime_sec` | `180s` | `10–600s` | Active execution budget (pauses while waiting in `awaiting_approval`) |
| `max_tool_output_bytes` | `32,768` | `1,024–262,144` | Bounds payload size (further scaled to fit model `context_length`) |
| `max_planning_iterations` | `10` | `1–20` | Prevents unbounded model loops |

Additional protections:
- **Duplicate Call Guard:** Identical `(tool_name, args)` calls that already succeeded cleanly twice in one task are blocked from re-executing and return a deterministic observation guiding Qwen to proceed or finish.
- **Context Budget Manager (`_budget_agent_messages`):** Compresses compact Ollama tool schemas (`TypedToolRegistry.to_ollama_schema()`) and trims older `tool` observations when approaching `settings.context_length` (`4096` default), preventing prompt-overflow failures during multi-step inspection.
- **Authorization Binding & Verification (`verify_task_execution`):** Pre-resolves `project.run_tests` execution details (`profile`, `project_dir`, `executable`, `command`, `executable_origin`, `env_keys`), validates them in Rust `PermissionBroker` (`take_pending_for_task` prevents cross-task invalidation and terminal events clear stale pending approvals), binds `approved_execution_plan` in `ToolExecutionContext`, and re-verifies on-disk SHA-256 via handle-based streaming (`hash_regular_file_sha256`).

---

## 3. Encrypted SQLCipher v2 Action Ledger

Migration `002_m3_agent_ledger` adds five relational tables inside the existing DPAPI-locked `nova.db`:
- `tasks`
- `task_steps`
- `tool_invocations`
- `approval_requests`
- `audit_events`

On intelligence server startup, `AgentLedgerRepository.mark_interrupted_tasks()` reconciles any active rows left open by an ungraceful shutdown as `failed` (`TASK_INTERRUPTED`) while preserving complete historical audit receipts.
