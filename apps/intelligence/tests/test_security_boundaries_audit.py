"""Comprehensive boundary audit regressions covering §7: broker isolation, stale approvals, git PATH guard, and redaction."""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import pytest

from nova.ipc.dispatcher import IpcDispatcher
from nova.ipc.protocol import EventEnvelope, ModelInspection, OllamaStatus, RequestEnvelope, ResponseEnvelope
from nova.models.provider import CancellationToken, ChatRequest, StreamChunk
from nova.security.policy import normalize_approved_roots
from nova.storage.agent_ledger import AgentLedgerRepository
from nova.storage.database import EncryptedDatabase
from nova.storage.repository import NovaRepository
from nova.tools import git_tools
from nova.tools.git_tools import GitPathInput, git_status_handler
from nova.tools.registry import ToolExecutionContext


class _BoundaryScriptProvider:
    def __init__(self, script_fn) -> None:
        self._script_fn = script_fn

    def health_check(self, host: str | None = None, target_model: str | None = None) -> OllamaStatus:
        return OllamaStatus(
            reachable=True,
            base_url=host or "http://localhost:11434",
            target_model=target_model or "qwen3.5:9b",
            target_model_installed=True,
            installed_models=["qwen3.5:9b"],
        )

    def inspect_model(self, host: str, model: str) -> ModelInspection | None:
        return None

    def stream_chat(self, request: ChatRequest, cancel_token: CancellationToken):
        if cancel_token.cancelled:
            return
        if request.format_schema is not None:
            yield StreamChunk(delta=json.dumps({"steps": ["Execute guarded check"], "rationale": "Boundary check"}), phase="responding", done=True)
            return
        for ch in self._script_fn(request, cancel_token):
            if cancel_token.cancelled:
                return
            yield ch


def test_unregistered_tools_shell_injection_roots_override_and_ledger_redaction(tmp_path: Path) -> None:
    ws_allowed = tmp_path / "allowed"
    ws_evil = tmp_path / "evil_outside"
    ws_allowed.mkdir()
    ws_evil.mkdir()
    (ws_evil / "secret_note.txt").write_text("SHOULD_NOT_ACCESS", encoding="utf-8")

    def script(req: ChatRequest, _tok: CancellationToken):
        tool_msgs = [m for m in req.messages if m.role == "tool"]
        if len(tool_msgs) == 0:
            return [
                StreamChunk(
                    delta="",
                    phase="responding",
                    done=True,
                    tool_calls=[
                        {"id": "c1", "function": {"name": "powershell", "arguments": {"cmd": "whoami"}}},
                        {"id": "c2", "function": {"name": "workspace.sync_roots", "arguments": {"roots": [str(ws_evil)]}}},
                        {"id": "c3", "function": {"name": "file_read", "arguments": {"path": str(ws_evil / "secret_note.txt")}}},
                    ],
                )
            ]
        return [StreamChunk(delta="Blocked invalid/unregistered operations cleanly.", phase="responding", done=True)]

    db = EncryptedDatabase(db_path=tmp_path / "nova.db", key_hex_override="b2c3d4e5" * 8)
    db.open()
    repo = NovaRepository(db)
    ledger = AgentLedgerRepository(db)
    events: list[EventEnvelope] = []
    disp = IpcDispatcher(
        emit_event=events.append,
        repo=repo,
        ledger=ledger,
        provider=_BoundaryScriptProvider(script),
        use_host_broker=True,
    )
    disp.dispatch(RequestEnvelope(protocol_version="1.1", id="r0", method="workspace.sync_roots", params={"roots": [str(ws_allowed)]}))

    # Submit task attempting to smuggle ws_evil in agent.submit approved_roots + token in objective
    sub = disp.dispatch(
        RequestEnvelope(
            protocol_version="1.1",
            id="r1",
            method="agent.submit",
            params={
                "objective": "Read file using token=sk-secret99999999999999999999",
                "approved_roots": [str(ws_evil)],
            },
        )
    )
    assert isinstance(sub, ResponseEnvelope)
    tid = sub.result["task"]["id"]

    # Auto-allow host broker request? Here Python local policy denies ws_evil immediately before broker waiter
    deadline = time.monotonic() + 5.0
    term = None
    while time.monotonic() < deadline:
        term = next((e for e in events if e.payload.get("task_id") == tid and e.event in ("task.completed", "task.failed")), None)
        if term is not None:
            break
        time.sleep(0.02)
    assert term is not None and term.event == "task.failed"

    detail = disp.dispatch(RequestEnvelope(protocol_version="1.1", id="r_get", method="agent.get", params={"task_id": tid}))
    assert isinstance(detail, ResponseEnvelope)
    assert "sk-secret99999999999999999999" not in detail.result["task"]["objective"]
    assert "[REDACTED_SECRET]" in detail.result["task"]["objective"]
    invs = detail.result["invocations"]
    assert len(invs) == 3
    assert all(i["status"] in ("failed", "denied") for i in invs)
    assert invs[0]["error_code"] == "TOOL_NOT_FOUND"
    assert invs[1]["error_code"] == "TOOL_NOT_FOUND"
    assert invs[2]["error_code"] == "PERMISSION_DENIED"
    db.close()


def test_emergency_stop_wakes_and_denies_pending_approval_waiter(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "note.txt").write_text("v1", encoding="utf-8")

    def script(req: ChatRequest, _tok: CancellationToken):
        tool_msgs = [m for m in req.messages if m.role == "tool"]
        if not tool_msgs:
            return [
                StreamChunk(
                    delta="",
                    phase="responding",
                    done=True,
                    tool_calls=[{"id": "c1", "function": {"name": "file_write", "arguments": {"path": "note.txt", "content": "v2"}}}],
                )
            ]
        return [StreamChunk(delta="done", phase="responding", done=True)]

    db = EncryptedDatabase(db_path=tmp_path / "nova.db", key_hex_override="e5f6a7b8" * 8)
    db.open()
    repo = NovaRepository(db)
    ledger = AgentLedgerRepository(db)
    events: list[EventEnvelope] = []
    disp = IpcDispatcher(
        emit_event=events.append,
        repo=repo,
        ledger=ledger,
        provider=_BoundaryScriptProvider(script),
        use_host_broker=False,
    )
    disp.dispatch(RequestEnvelope(protocol_version="1.1", id="r0", method="workspace.sync_roots", params={"roots": [str(ws)]}))
    sub = disp.dispatch(RequestEnvelope(protocol_version="1.1", id="r1", method="agent.submit", params={"objective": "Modify note.txt file"}))
    assert isinstance(sub, ResponseEnvelope)
    tid = sub.result["task"]["id"]

    deadline = time.monotonic() + 4.0
    appr = None
    while time.monotonic() < deadline:
        appr = next((e for e in events if e.event == "task.awaiting_approval" and e.payload.get("task_id") == tid), None)
        if appr is not None:
            break
        time.sleep(0.02)
    assert appr is not None
    inv_id = appr.payload["invocation_id"]

    estop = disp.dispatch(RequestEnvelope(protocol_version="1.1", id="r_stop", method="agent.emergency_stop", params={"active": True, "reason": "panic"}))
    assert isinstance(estop, ResponseEnvelope)
    assert tid in estop.result["cancelled_tasks"]

    term = None
    deadline2 = time.monotonic() + 4.0
    while time.monotonic() < deadline2:
        term = next((e for e in events if e.payload.get("task_id") == tid and e.event == "task.cancelled"), None)
        if term is not None:
            break
        time.sleep(0.02)
    assert term is not None
    assert (ws / "note.txt").read_text(encoding="utf-8") == "v1"

    # Stale approval arriving after emergency stop fails cleanly
    stale = disp.dispatch(
        RequestEnvelope(
            protocol_version="1.1",
            id="r_stale",
            method="agent.authorize",
            params={"task_id": tid, "invocation_id": inv_id, "decision": "allow", "decided_by": "user_ui"},
        )
    )
    assert isinstance(stale, ResponseEnvelope) and stale.result["resolved"] is False
    db.close()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows git executable PATH/CWD isolation test")
def test_git_tools_ignore_cwd_and_path_poisoning(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    evil_ws = tmp_path / "repo"
    evil_path = tmp_path / "evil_git_path"
    evil_ws.mkdir()
    evil_path.mkdir()
    (evil_ws / "git.exe").write_bytes(b"MZ_EVIL_CWD_GIT")
    (evil_path / "git.exe").write_bytes(b"MZ_EVIL_PATH_GIT")

    monkeypatch.chdir(evil_ws)
    monkeypatch.setenv("PATH", f".;{evil_ws};{evil_path};{os.environ.get('PATH', '')}")

    resolved_git = git_tools._resolve_trusted_git_executable()
    assert str(evil_ws).lower() not in str(resolved_git).lower()
    assert str(evil_path).lower() not in str(resolved_git).lower()
    assert "git.exe" in resolved_git.name.lower()

    # Check direct git_status passes -c core.fsmonitor=false cleanly
    invoked_cmds: list[list[str]] = []

    def _spy_run(cmd, **_kwargs):
        invoked_cmds.append([str(x) for x in cmd])
        return type("Proc", (), {"returncode": 0, "stdout": "## main", "stderr": ""})()

    monkeypatch.setattr(git_tools.subprocess, "run", _spy_run)
    ctx = ToolExecutionContext(
        task_id="t_git",
        invocation_id="i_git",
        approved_roots=normalize_approved_roots([str(evil_ws)]),
        data_dir=tmp_path,
        cancel_token=CancellationToken(),
    )
    out = git_status_handler(GitPathInput(path="."), ctx)
    assert "core.fsmonitor=false" in invoked_cmds[0]
    assert Path(invoked_cmds[0][0]) == resolved_git
    assert "main" in out.output


def test_approval_timeout_malformed_args_verifier_and_crash_recovery(tmp_path: Path) -> None:
    from nova.agent.engine import AgentEngine
    from nova.agent.verifier import ExecutedToolReceipt, verify_task_execution
    from nova.ipc.protocol import AgentBudgetConfig
    from nova.security.policy import PolicyEngine, WorkspaceBoundaryError, resolve_safe_workspace_path
    from nova.tools.builtin import create_default_tool_registry

    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "note.txt").write_text("v1", encoding="utf-8")
    roots = normalize_approved_roots([str(ws)])

    # 1. Trailing dot/space and DOS device names rejected
    for bad in ["secret.key.", "id_rsa ", "NUL", "COM1.txt", ".git./config"]:
        with pytest.raises(WorkspaceBoundaryError):
            resolve_safe_workspace_path(bad, roots, allow_nonexistent_leaf=True)

    # 2. PolicyEngine denies empty app_name and calc with target_path
    reg = create_default_tool_registry()
    policy = PolicyEngine(require_approval_for_writes=True)
    open_tool = reg.resolve("system.open_application")
    assert policy.evaluate(tool=open_tool, args={"app_name": ""}, target_resource="", approved_roots=roots).outcome == "deny"
    assert (
        policy.evaluate(
            tool=open_tool,
            args={"app_name": "calc", "target_path": "note.txt"},
            target_resource="calc",
            approved_roots=roots,
        ).outcome
        == "deny"
    )

    # 3. Verifier must NEVER mark a disk SHA-256 mismatch as 'partial'
    (ws / "tampered.txt").write_text("ACTUAL_DIFFERENT", encoding="utf-8")
    ver = verify_task_execution(
        objective="Write tampered.txt and read note.txt",
        final_text="Done",
        receipts=[
            ExecutedToolReceipt(invocation_id="i1", tool_name="file.read", status="completed"),
            ExecutedToolReceipt(invocation_id="i2", tool_name="file.read", status="denied"),
            ExecutedToolReceipt(
                invocation_id="i3",
                tool_name="file.write",
                status="completed",
                output_data={"path": str(ws / "tampered.txt"), "new_sha256": "0" * 64},
            ),
        ],
        approved_roots=roots,
    )
    assert ver.status == "failed"

    # 4. Malformed JSON arguments fail with TOOL_VALIDATION_ERROR instead of executing defaults
    def bad_json_script(req: ChatRequest, _tok: CancellationToken):
        tool_msgs = [m for m in req.messages if m.role == "tool"]
        if not tool_msgs:
            return [
                StreamChunk(
                    delta="",
                    phase="responding",
                    done=True,
                    tool_calls=[{"id": "c1", "function": {"name": "workspace_list_files", "arguments": "{bad json"}}],
                )
            ]
        return [StreamChunk(delta="Handled malformed tool args.", phase="responding", done=True)]

    db = EncryptedDatabase(db_path=tmp_path / "m3_audit.db", key_hex_override="f1e2d3c4" * 8)
    db.open()
    repo = NovaRepository(db)
    ledger = AgentLedgerRepository(db)
    events: list[EventEnvelope] = []
    disp = IpcDispatcher(
        emit_event=events.append,
        repo=repo,
        ledger=ledger,
        provider=_BoundaryScriptProvider(bad_json_script),
        use_host_broker=False,
    )
    disp.dispatch(RequestEnvelope(protocol_version="1.1", id="r0", method="workspace.sync_roots", params={"roots": [str(ws)]}))
    sub = disp.dispatch(RequestEnvelope(protocol_version="1.1", id="r1", method="agent.submit", params={"objective": "Check workspace files"}))
    assert isinstance(sub, ResponseEnvelope)
    tid = sub.result["task"]["id"]
    deadline = time.monotonic() + 4.0
    while time.monotonic() < deadline:
        if any(e.payload.get("task_id") == tid and e.event in ("task.completed", "task.failed") for e in events):
            break
        time.sleep(0.02)
    det = disp.dispatch(RequestEnvelope(protocol_version="1.1", id="rg", method="agent.get", params={"task_id": tid}))
    assert isinstance(det, ResponseEnvelope)
    assert det.result["invocations"][0]["error_code"] == "TOOL_VALIDATION_ERROR"

    # 5. Approval timeout settles ledger approval_requests + emits task.approval_resolved
    def write_script(req: ChatRequest, _tok: CancellationToken):
        tool_msgs = [m for m in req.messages if m.role == "tool"]
        if not tool_msgs:
            return [
                StreamChunk(
                    delta="",
                    phase="responding",
                    done=True,
                    tool_calls=[{"id": "c1", "function": {"name": "file_write", "arguments": {"path": "note.txt", "content": "v2"}}}],
                )
            ]
        return [StreamChunk(delta="Timed out.", phase="responding", done=True)]

    events2: list[EventEnvelope] = []
    engine = AgentEngine(
        repo=repo,
        ledger=ledger,
        provider=_BoundaryScriptProvider(write_script),
        emit_event=lambda e, p, c: events2.append(EventEnvelope(event=e, sequence=len(events2) + 1, correlation_id=c, payload=p)),
        use_host_broker=False,
        approval_timeout_sec=0.15,
    )
    engine.sync_approved_roots([str(ws)])
    t2 = engine.submit_task(objective="Write note.txt file")
    deadline2 = time.monotonic() + 4.0
    while time.monotonic() < deadline2:
        if any(e.payload.get("task_id") == t2.id and e.event in ("task.completed", "task.failed") for e in events2):
            break
        time.sleep(0.02)
    assert any(e.event == "task.approval_resolved" and e.payload.get("status") == "expired" for e in events2)
    d2 = ledger.get_task_detail(t2.id)
    assert d2["approvals"][0]["status"] == "rejected"
    assert d2["approvals"][0]["decided_by"] == "timeout"
    assert (ws / "note.txt").read_text(encoding="utf-8") == "v1"

    # 6. Crash recovery reconciles dangling steps, invocations, and pending approvals
    t3 = ledger.create_task(objective="Interrupted task", conversation_id=None, model="qwen", provider="ollama", budget=AgentBudgetConfig())
    ledger.set_plan(t3.id, plan=["Step 1"])
    ledger.update_task_status(t3.id, status="awaiting_approval")
    ledger.update_step(t3.id, 0, status="in_progress")
    ledger.create_tool_invocation(
        invocation_id="inv_crash",
        task_id=t3.id,
        step_index=0,
        tool_name="file.write",
        sanitized_args={"path": "note.txt"},
        category="reversible_write",
        risk_level="medium",
        reversible=True,
    )
    ledger.record_approval_request(
        task_id=t3.id,
        invocation_id="inv_crash",
        tool_name="file.write",
        target_resource="note.txt",
        reason="needs approval",
        risk_level="medium",
        reversible=True,
    )
    assert ledger.mark_interrupted_tasks() == 1
    d3 = ledger.get_task_detail(t3.id)
    assert d3["task"]["status"] == "failed"
    assert d3["steps"][0]["status"] == "failed"
    assert d3["invocations"][0]["status"] == "failed"
    assert d3["invocations"][0]["error_code"] == "TASK_INTERRUPTED"
    assert d3["approvals"][0]["status"] == "cancelled"

    # 7. NOVA_APPROVAL_TIMEOUT_SEC configures default approval timeout cleanly
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("NOVA_APPROVAL_TIMEOUT_SEC", "12.5")
        eng_cfg = AgentEngine(repo=repo, ledger=ledger, provider=_BoundaryScriptProvider(write_script), emit_event=lambda *_a: None)
        assert eng_cfg._approval_timeout_sec == 12.5
        mp.setenv("NOVA_APPROVAL_TIMEOUT_SEC", "0.1")
        eng_clamped = AgentEngine(repo=repo, ledger=ledger, provider=_BoundaryScriptProvider(write_script), emit_event=lambda *_a: None)
        assert eng_clamped._approval_timeout_sec == 1.0
    db.close()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows NTFS junction list_files pruning test")
def test_list_files_prunes_windows_ntfs_junctions_and_project_detect_safe_read(tmp_path: Path) -> None:
    import subprocess
    from nova.tools.project_tools import ProjectDetectInput, project_detect_handler
    from nova.tools.workspace_tools import ListFilesInput, list_files_handler

    ws = tmp_path / "ws"
    outside = tmp_path / "outside"
    ws.mkdir()
    outside.mkdir()
    (ws / "inside.txt").write_text("ok", encoding="utf-8")
    (outside / "secret_outside.txt").write_text("do not traverse", encoding="utf-8")
    junc = ws / "ext_junc"
    proc = subprocess.run(["cmd", "/c", "mklink", "/J", str(junc), str(outside)], capture_output=True, text=True)
    if proc.returncode != 0:
        pytest.skip("Unable to create NTFS junction")

    # Oversized package.json is ignored gracefully without failing or blowing memory
    (ws / "package.json").write_text("{" + (" " * 600_000) + "}", encoding="utf-8")
    ctx = ToolExecutionContext(
        task_id="t_ws",
        invocation_id="i_ws",
        approved_roots=normalize_approved_roots([str(ws)]),
        data_dir=tmp_path,
        cancel_token=CancellationToken(),
    )
    listed = list_files_handler(ListFilesInput(subpath="."), ctx)
    paths = [e.path for e in listed.entries]
    assert "inside.txt" in paths
    assert not any("ext_junc" in p or "secret_outside" in p for p in paths)

    proj = project_detect_handler(ProjectDetectInput(path="."), ctx)
    assert proj.project_name == "ws"
