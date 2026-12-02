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
