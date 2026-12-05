"""Unit and real-filesystem integration tests for M3 built-in workspace, file, git, project, and system tools."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from nova.models.provider import CancellationToken
from nova.security.policy import WorkspaceBoundaryError, normalize_approved_roots
from nova.tools.builtin import create_default_tool_registry
from nova.tools.registry import ToolExecutionContext


def _ctx(ws: Path, data_dir: Path) -> ToolExecutionContext:
    return ToolExecutionContext(
        task_id="task_tools_test",
        invocation_id="inv_tools_test",
        approved_roots=normalize_approved_roots([str(ws)]),
        data_dir=data_dir,
        cancel_token=CancellationToken(),
    )


def test_workspace_file_project_and_git_tools(tmp_path: Path) -> None:
    ws = tmp_path / "repo"
    data_dir = tmp_path / "data"
    ws.mkdir()
    data_dir.mkdir()

    (ws / "README.md").write_text("# NOVA Demo\nArchitecture overview line.", encoding="utf-8")
    (ws / "pyproject.toml").write_text('[project]\nname = "nova-demo"\nrequires-python = ">=3.13"\n', encoding="utf-8")
    (ws / ".env").write_text("SECRET_TOKEN=ghp_1234567890abcdef123456", encoding="utf-8")
    (ws / "binary.dat").write_bytes(b"\x00\x01\x02PNG")

    subprocess.run(["git", "-C", str(ws), "init"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(ws), "config", "user.name", "Test"], check=True)
    subprocess.run(["git", "-C", str(ws), "config", "user.email", "test@example.com"], check=True)
    subprocess.run(["git", "-C", str(ws), "add", "README.md", "pyproject.toml"], check=True)
    subprocess.run(["git", "-C", str(ws), "commit", "-m", "init"], check=True, capture_output=True)

    reg = create_default_tool_registry()
    assert len(reg.list_tools()) == 15
    ctx = _ctx(ws, data_dir)

    # List & search exclude .env and .git
    listed = reg.invoke(reg.resolve("workspace.list_files"), reg.validate_input(reg.resolve("workspace.list_files"), {}), ctx)
    names = [e["path"] for e in listed.data["entries"]]
    assert "README.md" in names
    assert ".env" not in names

    searched = reg.invoke(
        reg.resolve("workspace.search_files"),
        reg.validate_input(reg.resolve("workspace.search_files"), {"query": "Architecture"}),
        ctx,
    )
    assert any(m["path"] == "README.md" for m in searched.data["matches"])
    assert "ghp_1234567890abcdef123456" not in searched.model_payload_json

    meta = reg.invoke(
        reg.resolve("workspace.get_file_metadata"),
        reg.validate_input(reg.resolve("workspace.get_file_metadata"), {"path": "README.md"}),
        ctx,
    )
    assert meta.data["line_count"] == 2

    # File read fences untrusted content and rejects binary or .env
    read_out = reg.invoke(
        reg.resolve("file.read"),
        reg.validate_input(reg.resolve("file.read"), {"path": "README.md"}),
        ctx,
    )
    assert "BEGIN_UNTRUSTED_TOOL_OUTPUT" in read_out.data["content"]
    assert "NOVA Demo" in read_out.data["content"]

    with pytest.raises(WorkspaceBoundaryError):
        reg.invoke(reg.resolve("file.read"), reg.validate_input(reg.resolve("file.read"), {"path": ".env"}), ctx)
    with pytest.raises(ValueError):
        reg.invoke(reg.resolve("file.read"), reg.validate_input(reg.resolve("file.read"), {"path": "binary.dat"}), ctx)

    # Create, write (with backup), and rename
    created = reg.invoke(
        reg.resolve("file.create"),
        reg.validate_input(reg.resolve("file.create"), {"path": "notes/todo.txt", "content": "v1"}),
        ctx,
    )
    assert created.data["verified"] is True

    written = reg.invoke(
        reg.resolve("file.write"),
        reg.validate_input(reg.resolve("file.write"), {"path": "notes/todo.txt", "content": "v2"}),
        ctx,
    )
    assert written.data["verified"] is True
    assert written.data["previous_sha256"] != written.data["new_sha256"]
    assert Path(written.data["backup_path"]).read_text(encoding="utf-8") == "v1"

    renamed = reg.invoke(
        reg.resolve("file.rename"),
        reg.validate_input(reg.resolve("file.rename"), {"source_path": "notes/todo.txt", "destination_path": "notes/done.txt"}),
        ctx,
    )
    assert renamed.data["verified"] is True
    assert (ws / "notes" / "done.txt").read_text(encoding="utf-8") == "v2"

    # Project detect & Git read-only tools
    proj = reg.invoke(
        reg.resolve("project.detect"),
        reg.validate_input(reg.resolve("project.detect"), {"path": "."}),
        ctx,
    )
    assert "python" in proj.data["stacks"]
    assert proj.data["project_name"] == "nova-demo"

    g_stat = reg.invoke(reg.resolve("git.status"), reg.validate_input(reg.resolve("git.status"), {}), ctx)
    assert "notes/" in g_stat.data["output"]
    g_log = reg.invoke(reg.resolve("git.log"), reg.validate_input(reg.resolve("git.log"), {"limit": 5}), ctx)
    assert "init" in g_log.data["output"]
    g_diff = reg.invoke(reg.resolve("git.diff"), reg.validate_input(reg.resolve("git.diff"), {}), ctx)
    assert "git.diff" in g_diff.data["output"]


def test_system_stats_and_processes_no_shell(tmp_path: Path) -> None:
    reg = create_default_tool_registry()
    ctx = _ctx(tmp_path, tmp_path)

    stats = reg.invoke(reg.resolve("system.get_stats"), reg.validate_input(reg.resolve("system.get_stats"), {}), ctx)
    assert stats.data["cpu_cores"] >= 1
    assert stats.data["ram_total_mb"] > 0
    assert stats.data["disk_total_gb"] > 0

    procs = reg.invoke(reg.resolve("system.get_processes"), reg.validate_input(reg.resolve("system.get_processes"), {"limit": 5}), ctx)
    assert procs.data["total_processes"] > 0
    assert len(procs.data["processes"]) <= 5
