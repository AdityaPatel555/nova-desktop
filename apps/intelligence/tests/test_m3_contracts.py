"""Unit tests for M3 IPC protocol contracts, JSON Schemas, and Pydantic validators."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from nova.ipc.protocol import (
    AgentAuthorizeParams,
    AgentBudgetConfig,
    AgentEmergencyStopParams,
    AgentSubmitParams,
    AgentTaskRecord,
    ErrorCode,
    ToolMetadata,
    WorkspaceSyncRootsParams,
)


def test_m3_schema_file_valid_json_and_defs() -> None:
    schema_path = Path(__file__).resolve().parents[3] / "packages" / "contracts" / "json-schema" / "m3-agent.schema.json"
    data = json.loads(schema_path.read_text(encoding="utf-8"))
    assert data["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    defs = data["$defs"]
    for key in (
        "TaskStatus",
        "PermissionCategory",
        "RiskLevel",
        "AgentBudgetConfig",
        "ToolMetadata",
        "AgentStepRecord",
        "ToolInvocationRecord",
        "ApprovalRequestRecord",
        "AgentTaskRecord",
        "AgentSubmitParams",
        "AgentAuthorizeParams",
        "WorkspaceSyncRootsParams",
    ):
        assert key in defs


def test_m3_error_codes_and_budget_validation() -> None:
    for code in (
        "TOOL_NOT_FOUND",
        "TOOL_VALIDATION_ERROR",
        "PERMISSION_DENIED",
        "WORKSPACE_BOUNDARY_ERROR",
        "TASK_NOT_FOUND",
        "TASK_BUSY",
        "EMERGENCY_STOP_ACTIVE",
        "BUDGET_EXCEEDED",
        "APPROVAL_REJECTED",
    ):
        assert hasattr(ErrorCode, code)

    budget = AgentBudgetConfig()
    assert budget.max_steps == 8
    assert budget.max_tool_calls == 12
    assert budget.max_retries == 1

    with pytest.raises(ValidationError):
        AgentBudgetConfig(max_steps=0)
    with pytest.raises(ValidationError):
        AgentBudgetConfig(max_tool_calls=999)
    with pytest.raises(ValidationError):
        AgentSubmitParams(objective="   ")


def test_m3_param_models_strict() -> None:
    submit = AgentSubmitParams(objective="  Find README and summarize  ")
    assert submit.objective == "Find README and summarize"

    with pytest.raises(ValidationError):
        AgentSubmitParams(objective="Valid", unexpected="nope")  # type: ignore[call-arg]

    auth = AgentAuthorizeParams(
        task_id="task_1",
        invocation_id="inv_1",
        decision="allow",
        decided_by="user_ui",
    )
    assert auth.decision == "allow"

    with pytest.raises(ValidationError):
        AgentAuthorizeParams(task_id="task_1", invocation_id="inv_1", decision="maybe")  # type: ignore[arg-type]

    stop = AgentEmergencyStopParams(active=True, reason="panic")
    assert stop.active is True

    roots = WorkspaceSyncRootsParams(roots=[r"D:\dev\nova"])
    assert len(roots.roots) == 1

    task = AgentTaskRecord(
        id="task_1",
        objective="Inspect README",
        status="queued",
        model="qwen3.5:9b",
        provider="ollama",
        started_at="2026-12-02T10:00:00Z",
        updated_at="2026-12-02T10:00:00Z",
    )
    assert task.status == "queued"

    meta = ToolMetadata(
        name="file.read",
        wire_name="file_read",
        description="Read text file",
        permission_category="read_only",
        risk_level="low",
        timeout_sec=5.0,
        idempotent=True,
        reversible=True,
        input_schema={"type": "object"},
        output_schema={"type": "object"},
    )
    assert meta.name == "file.read"
