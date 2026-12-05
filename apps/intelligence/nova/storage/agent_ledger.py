"""Encrypted SQLCipher repository for NOVA M3 autonomous tasks and action ledger."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any

from nova.ipc.protocol import (
    AgentBudgetConfig,
    AgentStepRecord,
    AgentTaskRecord,
    ApprovalRequestRecord,
    AuditEventRecord,
    TaskStatus,
    ToolInvocationRecord,
)
from nova.security.policy import redact_secrets
from nova.storage.database import EncryptedDatabase


class TaskNotFoundError(Exception):
    """Raised when an agent task ID does not exist."""


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class AgentLedgerRepository:
    """Persists tasks, plan steps, sanitized tool invocations, approvals, and audit events."""

    def __init__(self, db: EncryptedDatabase) -> None:
        self._db = db

    def mark_interrupted_tasks(self) -> int:
        """Mark active tasks and dangling child records from an ungraceful previous shutdown."""
        with self._db.lock:
            conn = self._db.connection()
            now = _utc_now()
            with conn:
                rows = conn.execute(
                    "SELECT id FROM tasks WHERE status IN ('queued', 'planning', 'awaiting_approval', 'executing', 'verifying');"
                ).fetchall()
                interrupted_ids = [str(r["id"]) for r in rows]
                if not interrupted_ids:
                    return 0
                cur = conn.execute(
                    """
                    UPDATE tasks
                    SET status = 'failed',
                        completed_at = COALESCE(completed_at, ?),
                        updated_at = ?,
                        error_code = COALESCE(error_code, 'TASK_INTERRUPTED'),
                        error_message = COALESCE(error_message, 'Task interrupted by previous application exit.')
                    WHERE status IN ('queued', 'planning', 'awaiting_approval', 'executing', 'verifying');
                    """,
                    (now, now),
                )
                placeholders = ",".join("?" for _ in interrupted_ids)
                conn.execute(
                    f"""
                    UPDATE task_steps
                    SET status = 'failed',
                        completed_at = COALESCE(completed_at, ?)
                    WHERE task_id IN ({placeholders})
                      AND status IN ('pending', 'in_progress', 'awaiting_approval');
                    """,
                    (now, *interrupted_ids),
                )
                conn.execute(
                    f"""
                    UPDATE tool_invocations
                    SET status = 'failed',
                        error_code = COALESCE(error_code, 'TASK_INTERRUPTED'),
                        error_message = COALESCE(error_message, 'Tool execution interrupted by previous application exit.'),
                        completed_at = COALESCE(completed_at, ?)
                    WHERE task_id IN ({placeholders})
                      AND status IN ('pending', 'awaiting_approval', 'running');
                    """,
                    (now, *interrupted_ids),
                )
                conn.execute(
                    f"""
                    UPDATE approval_requests
                    SET status = 'cancelled',
                        decided_by = COALESCE(decided_by, 'shutdown_recovery'),
                        decided_at = COALESCE(decided_at, ?)
                    WHERE task_id IN ({placeholders})
                      AND status = 'pending';
                    """,
                    (now, *interrupted_ids),
                )
                return int(cur.rowcount or 0)

    def create_task(
        self,
        *,
        objective: str,
        conversation_id: str | None,
        model: str,
        provider: str,
        budget: AgentBudgetConfig,
    ) -> AgentTaskRecord:
        task_id = f"task_{uuid.uuid4().hex[:16]}"
        now = _utc_now()
        with self._db.lock:
            conn = self._db.connection()
            with conn:
                conn.execute(
                    """
                    INSERT INTO tasks (
                        id, conversation_id, objective, status, plan_json, model, provider,
                        max_steps, max_tool_calls, max_runtime_sec,
                        step_count, tool_call_count, approval_required_count,
                        started_at, updated_at
                    ) VALUES (?, ?, ?, 'queued', '[]', ?, ?, ?, ?, ?, 0, 0, 0, ?, ?);
                    """,
                    (
                        task_id,
                        conversation_id,
                        redact_secrets(objective),
                        model,
                        provider,
                        budget.max_steps,
                        budget.max_tool_calls,
                        budget.max_runtime_sec,
                        now,
                        now,
                    ),
                )
                self._insert_audit_locked(
                    conn, task_id=task_id, event_type="task.created", actor="system", summary="Task queued."
                )
        return self.get_task_record(task_id)

    def _row_to_task(self, row: Any) -> AgentTaskRecord:
        return AgentTaskRecord(
            id=row["id"],
            conversation_id=row["conversation_id"],
            objective=row["objective"],
            status=row["status"],
            plan=json.loads(row["plan_json"] or "[]"),
            plan_rationale=row["plan_rationale"],
            model=row["model"],
            provider=row["provider"],
            max_steps=int(row["max_steps"]),
            max_tool_calls=int(row["max_tool_calls"]),
            max_runtime_sec=float(row["max_runtime_sec"]),
            step_count=int(row["step_count"]),
            tool_call_count=int(row["tool_call_count"]),
            approval_required_count=int(row["approval_required_count"]),
            started_at=row["started_at"],
            completed_at=row["completed_at"],
            updated_at=row["updated_at"],
            summary=row["summary"],
            verification_status=row["verification_status"],
            verification_summary=row["verification_summary"],
            error_code=row["error_code"],
            error_message=row["error_message"],
        )

    def get_task_record(self, task_id: str) -> AgentTaskRecord:
        with self._db.lock:
            conn = self._db.connection()
            row = conn.execute("SELECT * FROM tasks WHERE id = ?;", (task_id,)).fetchone()
            if row is None:
                raise TaskNotFoundError(f"Task '{task_id}' not found.")
            return self._row_to_task(row)

    def list_tasks(self, limit: int = 50) -> list[AgentTaskRecord]:
        with self._db.lock:
            conn = self._db.connection()
            rows = conn.execute(
                "SELECT * FROM tasks ORDER BY started_at DESC, rowid DESC LIMIT ?;",
                (limit,),
            ).fetchall()
            return [self._row_to_task(r) for r in rows]

    def get_task_detail(self, task_id: str) -> dict[str, Any]:
        with self._db.lock:
            task = self.get_task_record(task_id)
            conn = self._db.connection()
            step_rows = conn.execute(
                "SELECT * FROM task_steps WHERE task_id = ? ORDER BY step_index ASC;",
                (task_id,),
            ).fetchall()
            inv_rows = conn.execute(
                "SELECT * FROM tool_invocations WHERE task_id = ? ORDER BY rowid ASC;",
                (task_id,),
            ).fetchall()
            app_rows = conn.execute(
                "SELECT * FROM approval_requests WHERE task_id = ? ORDER BY rowid ASC;",
                (task_id,),
            ).fetchall()
            audit_rows = conn.execute(
                "SELECT * FROM audit_events WHERE task_id = ? ORDER BY rowid ASC;",
                (task_id,),
            ).fetchall()

            steps = [
                AgentStepRecord(
                    id=r["id"],
                    task_id=r["task_id"],
                    step_index=int(r["step_index"]),
                    title=r["title"],
                    status=r["status"],
                    detail=r["detail"],
                    started_at=r["started_at"],
                    completed_at=r["completed_at"],
                ).model_dump()
                for r in step_rows
            ]
            invocations = [
                ToolInvocationRecord(
                    id=r["id"],
                    task_id=r["task_id"],
                    step_index=int(r["step_index"]),
                    tool_name=r["tool_name"],
                    sanitized_args=json.loads(r["sanitized_args_json"] or "{}"),
                    category=r["category"],
                    risk_level=r["risk_level"],
                    reversible=bool(r["reversible"]),
                    permission_decision=r["permission_decision"],
                    decision_reason=r["decision_reason"],
                    approved_by=r["approved_by"],
                    status=r["status"],
                    result_summary=r["result_summary"],
                    output_hash=r["output_hash"],
                    error_code=r["error_code"],
                    error_message=r["error_message"],
                    started_at=r["started_at"],
                    completed_at=r["completed_at"],
                    duration_ms=r["duration_ms"],
                ).model_dump()
                for r in inv_rows
            ]
            approvals = [
                ApprovalRequestRecord(
                    id=r["id"],
                    task_id=r["task_id"],
                    invocation_id=r["invocation_id"],
                    tool_name=r["tool_name"],
                    target_resource=r["target_resource"],
                    reason=r["reason"],
                    risk_level=r["risk_level"],
                    reversible=bool(r["reversible"]),
                    status=r["status"],
                    decided_by=r["decided_by"],
                    created_at=r["created_at"],
                    decided_at=r["decided_at"],
                ).model_dump()
                for r in app_rows
            ]
            audits = [
                AuditEventRecord(
                    id=r["id"],
                    task_id=r["task_id"],
                    event_type=r["event_type"],
                    actor=r["actor"],
                    summary=r["summary"],
                    created_at=r["created_at"],
                ).model_dump()
                for r in audit_rows
            ]
            return {
                "task": task.model_dump(),
                "steps": steps,
                "invocations": invocations,
                "approvals": approvals,
                "audit_events": audits,
            }

    def set_plan(self, task_id: str, *, plan: list[str], rationale: str | None = None) -> list[AgentStepRecord]:
        now = _utc_now()
        with self._db.lock:
            conn = self._db.connection()
            steps: list[AgentStepRecord] = []
            with conn:
                conn.execute("DELETE FROM task_steps WHERE task_id = ?;", (task_id,))
                for idx, title in enumerate(plan):
                    step_id = f"step_{uuid.uuid4().hex[:12]}"
                    conn.execute(
                        """
                        INSERT INTO task_steps (id, task_id, step_index, title, status)
                        VALUES (?, ?, ?, ?, 'pending');
                        """,
                        (step_id, task_id, idx, title),
                    )
                    steps.append(
                        AgentStepRecord(
                            id=step_id,
                            task_id=task_id,
                            step_index=idx,
                            title=title,
                            status="pending",
                        )
                    )
                conn.execute(
                    """
                    UPDATE tasks
                    SET plan_json = ?, plan_rationale = ?, updated_at = ?
                    WHERE id = ?;
                    """,
                    (json.dumps(plan), rationale, now, task_id),
                )
            return steps

    def update_step(
        self,
        task_id: str,
        step_index: int,
        *,
        status: str,
        detail: str | None = None,
    ) -> None:
        now = _utc_now()
        with self._db.lock:
            conn = self._db.connection()
            with conn:
                if status == "in_progress":
                    conn.execute(
                        """
                        UPDATE task_steps
                        SET status = ?, detail = COALESCE(?, detail), started_at = COALESCE(started_at, ?)
                        WHERE task_id = ? AND step_index = ?;
                        """,
                        (status, detail, now, task_id, step_index),
                    )
                else:
                    done_ts = now if status in ("completed", "failed", "cancelled", "skipped") else None
                    conn.execute(
                        """
                        UPDATE task_steps
                        SET status = ?, detail = COALESCE(?, detail), completed_at = COALESCE(completed_at, ?)
                        WHERE task_id = ? AND step_index = ?;
                        """,
                        (status, detail, done_ts, task_id, step_index),
                    )

    def update_task_status(
        self,
        task_id: str,
        *,
        status: TaskStatus,
        step_count: int | None = None,
        tool_call_count: int | None = None,
        summary: str | None = None,
        verification_status: str | None = None,
        verification_summary: str | None = None,
        error_code: str | None = None,
        error_message: str | None = None,
    ) -> AgentTaskRecord:
        now = _utc_now()
        terminal = status in ("completed", "failed", "cancelled")
        with self._db.lock:
            conn = self._db.connection()
            with conn:
                conn.execute(
                    """
                    UPDATE tasks
                    SET status = ?,
                        step_count = COALESCE(?, step_count),
                        tool_call_count = COALESCE(?, tool_call_count),
                        updated_at = ?,
                        completed_at = CASE WHEN ? THEN COALESCE(completed_at, ?) ELSE completed_at END,
                        summary = COALESCE(?, summary),
                        verification_status = COALESCE(?, verification_status),
                        verification_summary = COALESCE(?, verification_summary),
                        error_code = COALESCE(?, error_code),
                        error_message = COALESCE(?, error_message)
                    WHERE id = ?;
                    """,
                    (
                        status,
                        step_count,
                        tool_call_count,
                        now,
                        1 if terminal else 0,
                        now,
                        redact_secrets(summary) if summary else None,
                        verification_status,
                        redact_secrets(verification_summary) if verification_summary else None,
                        error_code,
                        redact_secrets(error_message) if error_message else None,
                        task_id,
                    ),
                )
        return self.get_task_record(task_id)

    def create_tool_invocation(
        self,
        *,
        invocation_id: str,
        task_id: str,
        step_index: int,
        tool_name: str,
        sanitized_args: dict[str, Any],
        category: str,
        risk_level: str,
        reversible: bool,
    ) -> None:
        now = _utc_now()
        with self._db.lock:
            conn = self._db.connection()
            with conn:
                conn.execute(
                    """
                    INSERT INTO tool_invocations (
                        id, task_id, step_index, tool_name, sanitized_args_json,
                        category, risk_level, reversible, permission_decision, status, started_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', 'pending', ?);
                    """,
                    (
                        invocation_id,
                        task_id,
                        step_index,
                        tool_name,
                        json.dumps(sanitized_args, ensure_ascii=False),
                        category,
                        risk_level,
                        int(reversible),
                        now,
                    ),
                )

    def record_approval_request(
        self,
        *,
        task_id: str,
        invocation_id: str,
        tool_name: str,
        target_resource: str,
        reason: str,
        risk_level: str,
        reversible: bool,
    ) -> ApprovalRequestRecord:
        req_id = f"appr_{uuid.uuid4().hex[:12]}"
        now = _utc_now()
        safe_reason = redact_secrets(reason)
        with self._db.lock:
            conn = self._db.connection()
            with conn:
                conn.execute(
                    """
                    INSERT INTO approval_requests (
                        id, task_id, invocation_id, tool_name, target_resource,
                        reason, risk_level, reversible, status, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?);
                    """,
                    (
                        req_id,
                        task_id,
                        invocation_id,
                        tool_name,
                        redact_secrets(target_resource),
                        safe_reason,
                        risk_level,
                        int(reversible),
                        now,
                    ),
                )
                conn.execute(
                    "UPDATE tasks SET approval_required_count = approval_required_count + 1, updated_at = ? WHERE id = ?;",
                    (now, task_id),
                )
                conn.execute(
                    "UPDATE tool_invocations SET status = 'awaiting_approval' WHERE id = ?;",
                    (invocation_id,),
                )
        return ApprovalRequestRecord(
            id=req_id,
            task_id=task_id,
            invocation_id=invocation_id,
            tool_name=tool_name,
            target_resource=redact_secrets(target_resource),
            reason=safe_reason,
            risk_level=risk_level,  # type: ignore[arg-type]
            reversible=reversible,
            status="pending",
            created_at=now,
        )

    def resolve_approval_request(
        self,
        *,
        invocation_id: str,
        approved: bool,
        decided_by: str,
        reason: str | None = None,
        cancelled: bool = False,
    ) -> None:
        now = _utc_now()
        app_status = "approved" if approved else ("cancelled" if cancelled else "rejected")
        perm_dec = "approved_by_user" if approved else "rejected_by_user"
        safe_reason = redact_secrets(reason) if reason else None
        with self._db.lock:
            conn = self._db.connection()
            with conn:
                conn.execute(
                    """
                    UPDATE approval_requests
                    SET status = ?, decided_by = ?, decided_at = ?
                    WHERE invocation_id = ? AND status = 'pending';
                    """,
                    (app_status, decided_by, now, invocation_id),
                )
                conn.execute(
                    """
                    UPDATE tool_invocations
                    SET permission_decision = ?, decision_reason = COALESCE(?, decision_reason), approved_by = ?
                    WHERE id = ?;
                    """,
                    (perm_dec, safe_reason, decided_by, invocation_id),
                )

    def update_tool_invocation(
        self,
        *,
        invocation_id: str,
        permission_decision: str | None = None,
        decision_reason: str | None = None,
        approved_by: str | None = None,
        status: str | None = None,
        result_summary: str | None = None,
        output_hash: str | None = None,
        error_code: str | None = None,
        error_message: str | None = None,
        duration_ms: float | None = None,
    ) -> None:
        now = _utc_now()
        terminal = status in ("completed", "denied", "failed", "cancelled")
        with self._db.lock:
            conn = self._db.connection()
            with conn:
                conn.execute(
                    """
                    UPDATE tool_invocations
                    SET permission_decision = COALESCE(?, permission_decision),
                        decision_reason = COALESCE(?, decision_reason),
                        approved_by = COALESCE(?, approved_by),
                        status = COALESCE(?, status),
                        result_summary = COALESCE(?, result_summary),
                        output_hash = COALESCE(?, output_hash),
                        error_code = COALESCE(?, error_code),
                        error_message = COALESCE(?, error_message),
                        duration_ms = COALESCE(?, duration_ms),
                        completed_at = CASE WHEN ? THEN COALESCE(completed_at, ?) ELSE completed_at END
                    WHERE id = ?;
                    """,
                    (
                        permission_decision,
                        redact_secrets(decision_reason) if decision_reason else None,
                        approved_by,
                        status,
                        redact_secrets(result_summary) if result_summary else None,
                        output_hash,
                        error_code,
                        redact_secrets(error_message) if error_message else None,
                        duration_ms,
                        1 if terminal else 0,
                        now,
                        invocation_id,
                    ),
                )

    def record_audit_event(self, *, task_id: str, event_type: str, actor: str, summary: str) -> None:
        with self._db.lock:
            conn = self._db.connection()
            with conn:
                self._insert_audit_locked(
                    conn,
                    task_id=task_id,
                    event_type=event_type,
                    actor=actor,
                    summary=redact_secrets(summary),
                )

    @staticmethod
    def _insert_audit_locked(conn: Any, *, task_id: str, event_type: str, actor: str, summary: str) -> None:
        conn.execute(
            """
            INSERT INTO audit_events (id, task_id, event_type, actor, summary, created_at)
            VALUES (?, ?, ?, ?, ?, ?);
            """,
            (f"aud_{uuid.uuid4().hex[:12]}", task_id, event_type, actor, summary, _utc_now()),
        )
