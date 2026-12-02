"""Unit tests for M3 typed tool registry, Pydantic schemas, timeouts, and truncation."""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from pydantic import BaseModel, ConfigDict, Field

from nova.models.provider import CancellationToken
from nova.tools.registry import (
    ToolDefinition,
    ToolExecutionContext,
    ToolNotFoundError,
    ToolTimeoutError,
    ToolValidationError,
    TypedToolRegistry,
)


class _StrictInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(min_length=1, max_length=64)
    limit: int = Field(default=5, ge=1, le=20)


class _StrictOutput(BaseModel):
    matches: list[str]
    note: str = ""


def _echo_handler(args: _StrictInput, _ctx: ToolExecutionContext) -> _StrictOutput:
    return _StrictOutput(matches=[f"item:{args.query}"], note="ok")


def test_registry_registration_lookup_and_ollama_schema(tmp_path: Path) -> None:
    reg = TypedToolRegistry()
    tool = ToolDefinition(
        name="workspace.search_files",
        description="Search workspace files",
        input_model=_StrictInput,
        output_model=_StrictOutput,
        permission_category="read_only",
        risk_level="low",
        handler=_echo_handler,
        timeout_sec=5.0,
    )
    reg.register(tool)

    # Duplicate rejected
    with pytest.raises(ValueError):
        reg.register(tool)

    # Resolve by dotted canonical name or underscore Ollama wire name
    assert reg.resolve("workspace.search_files").name == "workspace.search_files"
    assert reg.resolve("workspace_search_files").name == "workspace.search_files"

    with pytest.raises(ToolNotFoundError):
        reg.resolve("shell.exec")

    ollama_tools = reg.to_ollama_tools()
    assert len(ollama_tools) == 1
    assert ollama_tools[0]["function"]["name"] == "workspace_search_files"
    assert "query" in ollama_tools[0]["function"]["parameters"]["properties"]

    # Validate strict arguments
    with pytest.raises(ToolValidationError):
        reg.validate_input(tool, {"query": "", "limit": 5})
    with pytest.raises(ToolValidationError):
        reg.validate_input(tool, {"query": "readme", "extra_field": 1})

    validated = reg.validate_input(tool, {"query": "readme"})
    ctx = ToolExecutionContext(
        task_id="t1",
        invocation_id="i1",
        approved_roots=(tmp_path,),
        data_dir=tmp_path,
        cancel_token=CancellationToken(),
    )
    res = reg.invoke(tool, validated, ctx)
    assert res.data["matches"] == ["item:readme"]
    assert len(res.output_hash) == 16


def test_registry_timeout_and_output_truncation(tmp_path: Path) -> None:
    reg = TypedToolRegistry()

    def _slow(_args: _StrictInput, _ctx: ToolExecutionContext) -> _StrictOutput:
        time.sleep(0.4)
        return _StrictOutput(matches=["late"])

    def _huge(_args: _StrictInput, _ctx: ToolExecutionContext) -> _StrictOutput:
        return _StrictOutput(matches=["x"], note="A" * 5000)

    slow_tool = ToolDefinition(
        name="demo.slow",
        description="Slow tool",
        input_model=_StrictInput,
        output_model=_StrictOutput,
        permission_category="read_only",
        risk_level="low",
        handler=_slow,
        timeout_sec=0.05,
    )
    huge_tool = ToolDefinition(
        name="demo.huge",
        description="Large output tool",
        input_model=_StrictInput,
        output_model=_StrictOutput,
        permission_category="read_only",
        risk_level="low",
        handler=_huge,
        timeout_sec=2.0,
    )
    reg.register(slow_tool)
    reg.register(huge_tool)

    ctx = ToolExecutionContext(
        task_id="t2",
        invocation_id="i2",
        approved_roots=(tmp_path,),
        data_dir=tmp_path,
        cancel_token=CancellationToken(),
        max_output_bytes=512,
    )

    with pytest.raises(ToolTimeoutError):
        reg.invoke(slow_tool, reg.validate_input(slow_tool, {"query": "a"}), ctx)

    huge_out = reg.invoke(huge_tool, reg.validate_input(huge_tool, {"query": "a"}), ctx)
    assert huge_out.truncated is True
    assert len(huge_out.model_payload_json.encode("utf-8")) <= 512
