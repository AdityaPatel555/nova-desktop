"""Tests for M3 encrypted SQLCipher schema v2, agent action ledger, approvals, and crash recovery."""

from __future__ import annotations

from pathlib import Path

from nova.ipc.protocol import AgentBudgetConfig
from nova.storage.agent_ledger import AgentLedgerRepository
from nova.storage.database import EncryptedDatabase
from nova.storage.migrations import MIGRATIONS


def test_sqlcipher_v2_agent_ledger_and_interrupted_recovery(tmp_path: Path) -> None:
    db_path = tmp_path / "agent.db"
    key_hex = "b2c3d4e5" * 8
    db = EncryptedDatabase(db_path=db_path, key_hex_override=key_hex)
    db.open()

    applied = [
        int(r[0]) for r in db.connection().execute("SELECT version FROM schema_migrations ORDER BY version;").fetchall()
    ]
    assert applied == [v for v, _, _ in MIGRATIONS]

    ledger = AgentLedgerRepository(db)
    task = ledger.create_task(
        objective="Inspect README and run pytest with token sk-secret12345678901234567890",
        conversation_id=None,
        model="qwen3.5:9b",
        provider="ollama",
        budget=AgentBudgetConfig(max_steps=6, max_tool_calls=8),
    )
    assert "[REDACTED_SECRET]" in task.objective

    steps = ledger.set_plan(task.id, plan=["Find README", "Read README", "Verify summary"], rationale="Direct check")
    assert len(steps) == 3

    ledger.update_task_status(task.id, status="executing", step_count=1, tool_call_count=1)
    ledger.update_step(task.id, 0, status="completed", detail="Found README.md")

    ledger.create_tool_invocation(
        invocation_id="inv_1",
        task_id=task.id,
        step_index=1,
        tool_name="file.write",
        sanitized_args={"path": "notes.txt", "content": "<10 chars>"},
        category="reversible_write",
        risk_level="medium",
        reversible=True,
    )
    appr = ledger.record_approval_request(
        task_id=task.id,
        invocation_id="inv_1",
        tool_name="file.write",
        target_resource="notes.txt",
        reason="Requires approval",
        risk_level="medium",
        reversible=True,
    )
    assert appr.status == "pending"

    ledger.resolve_approval_request(invocation_id="inv_1", approved=True, decided_by="user_ui", reason="Approved")
    ledger.update_tool_invocation(
        invocation_id="inv_1",
        status="completed",
        result_summary="Wrote 2 bytes",
        output_hash="abcd1234abcd1234",
        duration_ms=4.2,
    )
    ledger.record_audit_event(task_id=task.id, event_type="tool.executed", actor="agent", summary="file.write ok")

    detail = ledger.get_task_detail(task.id)
    assert detail["task"]["approval_required_count"] == 1
    assert detail["invocations"][0]["permission_decision"] == "approved_by_user"
    assert detail["approvals"][0]["status"] == "approved"
    assert len(detail["audit_events"]) == 2

    # Unclean restart simulation: leave task in executing, reopen, and recover
    db.close()
    db2 = EncryptedDatabase(db_path=db_path, key_hex_override=key_hex)
    db2.open()
    ledger2 = AgentLedgerRepository(db2)
    recovered = ledger2.mark_interrupted_tasks()
    assert recovered == 1
    reloaded = ledger2.get_task_record(task.id)
    assert reloaded.status == "failed"
    assert reloaded.error_code == "TASK_INTERRUPTED"
    assert not db_path.read_bytes().startswith(b"SQLite format 3")
    db2.close()
