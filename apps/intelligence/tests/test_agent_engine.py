"""Unit tests for M3 agent state machine, tool loop, budgets, approvals, cancellation, and verifier."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Iterator

from nova.ipc.dispatcher import IpcDispatcher
from nova.ipc.protocol import EventEnvelope, ModelInspection, OllamaStatus, RequestEnvelope, ResponseEnvelope
from nova.models.provider import CancellationToken, ChatRequest, StreamChunk
from nova.storage.agent_ledger import AgentLedgerRepository
from nova.storage.database import EncryptedDatabase
from nova.storage.repository import NovaRepository


class _ScriptedAgentProvider:
    def __init__(self, script_fn) -> None:
        self._script_fn = script_fn
        self.requests: list[ChatRequest] = []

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

    def stream_chat(self, request: ChatRequest, cancel_token: CancellationToken) -> Iterator[StreamChunk]:
        self.requests.append(request)
        if cancel_token.cancelled:
            return
        chunks = self._script_fn(request, len(self.requests), cancel_token)
        for ch in chunks:
            if cancel_token.cancelled:
                return
            yield ch


def _setup(tmp_path: Path, provider: _ScriptedAgentProvider, *, use_host_broker: bool = False):
    db = EncryptedDatabase(db_path=tmp_path / "nova.db", key_hex_override="c3d4e5f6" * 8)
    db.open()
    repo = NovaRepository(db)
    ledger = AgentLedgerRepository(db)
    events: list[EventEnvelope] = []
    disp = IpcDispatcher(
        emit_event=events.append,
        repo=repo,
        ledger=ledger,
        provider=provider,
        use_host_broker=use_host_broker,
    )
    ws = tmp_path / "ws"
    ws.mkdir(exist_ok=True)
    return db, disp, events, ws


def _wait_terminal(events: list[EventEnvelope], task_id: str, timeout: float = 5.0) -> EventEnvelope | None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        for e in events:
            if e.payload.get("task_id") == task_id and e.event in ("task.completed", "task.failed", "task.cancelled"):
                return e
        time.sleep(0.02)
    return None


def test_agent_multi_step_execution_and_verification(tmp_path: Path) -> None:
    def script(req: ChatRequest, _call_no: int, _tok: CancellationToken):
        if req.format_schema is not None:
            return [
                StreamChunk(
                    delta=json.dumps({"steps": ["Search README", "Read README", "Summarize"], "rationale": "Locate and read"}),
                    phase="responding",
                    done=True,
                )
            ]
        tool_msgs = [m for m in req.messages if m.role == "tool"]
        if len(tool_msgs) == 0:
            return [
                StreamChunk(
                    delta="",
                    phase="responding",
                    done=True,
                    tool_calls=[{"id": "c1", "function": {"name": "workspace_search_files", "arguments": {"query": "NOVA"}}}],
                )
            ]
        if len(tool_msgs) == 1:
            return [
                StreamChunk(
                    delta="",
                    phase="responding",
                    done=True,
                    tool_calls=[{"id": "c2", "function": {"name": "file_read", "arguments": {"path": "README.md"}}}],
                )
            ]
        return [StreamChunk(delta="README describes NOVA M3 architecture.", phase="responding", done=True)]

    db, disp, events, ws = _setup(tmp_path, _ScriptedAgentProvider(script))
    (ws / "README.md").write_text("# NOVA\nArchitecture details.", encoding="utf-8")

    disp.dispatch(RequestEnvelope(protocol_version="1.1", id="r0", method="workspace.sync_roots", params={"roots": [str(ws)]}))
    sub = disp.dispatch(
        RequestEnvelope(
            protocol_version="1.1",
            id="r1",
            method="agent.submit",
            params={"objective": "Find README and summarize workspace"},
        )
    )
    assert isinstance(sub, ResponseEnvelope)
    task_id = sub.result["task"]["id"]

    done_evt = _wait_terminal(events, task_id)
    assert done_evt is not None
    assert done_evt.event == "task.completed"
    assert done_evt.payload["verification_status"] == "verified"

    detail = disp.dispatch(RequestEnvelope(protocol_version="1.1", id="r2", method="agent.get", params={"task_id": task_id}))
    assert isinstance(detail, ResponseEnvelope)
    assert detail.result["task"]["status"] == "completed"
    assert len(detail.result["invocations"]) == 2
    assert all(i["status"] == "completed" for i in detail.result["invocations"])
    db.close()


def test_agent_approval_flow_and_rejection_and_denial(tmp_path: Path) -> None:
    def script(req: ChatRequest, _call_no: int, _tok: CancellationToken):
        if req.format_schema is not None:
            return [StreamChunk(delta="", phase="responding", done=True)]
        tool_msgs = [m for m in req.messages if m.role == "tool"]
        if len(tool_msgs) == 0:
            return [
                StreamChunk(
                    delta="",
                    phase="responding",
                    done=True,
                    tool_calls=[{"id": "c1", "function": {"name": "file_write", "arguments": {"path": "notes.txt", "content": "updated"}}}],
                )
            ]
        return [StreamChunk(delta="Finished write check.", phase="responding", done=True)]

    db, disp, events, ws = _setup(tmp_path, _ScriptedAgentProvider(script))
    (ws / "notes.txt").write_text("original", encoding="utf-8")
    disp.dispatch(RequestEnvelope(protocol_version="1.1", id="r0", method="workspace.sync_roots", params={"roots": [str(ws)]}))

    # 1. User approves write
    sub = disp.dispatch(RequestEnvelope(protocol_version="1.1", id="r1", method="agent.submit", params={"objective": "Update notes.txt file"}))
    assert isinstance(sub, ResponseEnvelope)
    tid = sub.result["task"]["id"]

    deadline = time.monotonic() + 4.0
    appr_evt = None
    while time.monotonic() < deadline:
        appr_evt = next((e for e in events if e.event == "task.awaiting_approval" and e.payload.get("task_id") == tid), None)
        if appr_evt is not None:
            break
        time.sleep(0.02)
    assert appr_evt is not None

    inv_id = appr_evt.payload["invocation_id"]
    disp.dispatch(
        RequestEnvelope(
            protocol_version="1.1",
            id="r_auth",
            method="agent.authorize",
            params={"task_id": tid, "invocation_id": inv_id, "decision": "allow", "decided_by": "user_ui"},
        )
    )
    done = _wait_terminal(events, tid)
    assert done is not None and done.event == "task.completed"
    assert (ws / "notes.txt").read_text(encoding="utf-8") == "updated"

    # 2. User rejects write -> verification marks failure honestly
    events.clear()
    sub2 = disp.dispatch(RequestEnvelope(protocol_version="1.1", id="r2", method="agent.submit", params={"objective": "Write notes.txt file"}))
    assert isinstance(sub2, ResponseEnvelope)
    tid2 = sub2.result["task"]["id"]
    deadline = time.monotonic() + 4.0
    appr2 = None
    while time.monotonic() < deadline:
        appr2 = next((e for e in events if e.event == "task.awaiting_approval" and e.payload.get("task_id") == tid2), None)
        if appr2 is not None:
            break
        time.sleep(0.02)
    assert appr2 is not None
    disp.dispatch(
        RequestEnvelope(
            protocol_version="1.1",
            id="r_deny",
            method="agent.authorize",
            params={"task_id": tid2, "invocation_id": appr2.payload["invocation_id"], "decision": "deny", "decided_by": "user_ui"},
        )
    )
    done2 = _wait_terminal(events, tid2)
    assert done2 is not None and done2.event == "task.failed"
    assert (ws / "notes.txt").read_text(encoding="utf-8") == "updated"
    db.close()


def test_agent_duplicate_loop_guard_cancellation_and_emergency_stop(tmp_path: Path) -> None:
    def dup_script(req: ChatRequest, _call_no: int, _tok: CancellationToken):
        if req.format_schema is not None:
            return [StreamChunk(delta="", phase="responding", done=True)]
        # Keep requesting identical call repeatedly until budget or duplicate block forces termination
        tool_msgs = [m for m in req.messages if m.role == "tool"]
        if len(tool_msgs) >= 3 and "Duplicate identical tool call blocked" in tool_msgs[-1].content:
            return [StreamChunk(delta="Listed files once and stopped duplicate call.", phase="responding", done=True)]
        return [
            StreamChunk(
                delta="",
                phase="responding",
                done=True,
                tool_calls=[{"id": f"dup_{len(tool_msgs)}", "function": {"name": "workspace_list_files", "arguments": {"subpath": "."}}}],
            )
        ]

    db, disp, events, ws = _setup(tmp_path, _ScriptedAgentProvider(dup_script))
    (ws / "a.txt").write_text("hi", encoding="utf-8")
    disp.dispatch(RequestEnvelope(protocol_version="1.1", id="r0", method="workspace.sync_roots", params={"roots": [str(ws)]}))

    sub = disp.dispatch(
        RequestEnvelope(
            protocol_version="1.1",
            id="r1",
            method="agent.submit",
            params={"objective": "List workspace files", "budget": {"max_steps": 4, "max_tool_calls": 6}},
        )
    )
    assert isinstance(sub, ResponseEnvelope)
    tid = sub.result["task"]["id"]
    done = _wait_terminal(events, tid)
    assert done is not None and done.event == "task.completed"
    detail = disp.dispatch(RequestEnvelope(protocol_version="1.1", id="r2", method="agent.get", params={"task_id": tid}))
    assert isinstance(detail, ResponseEnvelope)
    # 3rd identical invocation was blocked from running
    assert len(detail.result["invocations"]) == 2

    # Emergency stop cancels active task and blocks subsequent submissions
    def slow_script(req: ChatRequest, _call_no: int, tok: CancellationToken):
        if req.format_schema is not None:
            return [StreamChunk(delta="", phase="responding", done=True)]
        for _ in range(40):
            if tok.cancelled:
                return []
            time.sleep(0.05)
        return [StreamChunk(delta="never", phase="responding", done=True)]

    db2, disp2, events2, ws2 = _setup(tmp_path / "sub2", _ScriptedAgentProvider(slow_script))
    disp2.dispatch(RequestEnvelope(protocol_version="1.1", id="rs", method="workspace.sync_roots", params={"roots": [str(ws2)]}))
    sub_slow = disp2.dispatch(RequestEnvelope(protocol_version="1.1", id="r3", method="agent.submit", params={"objective": "Long running task"}))
    assert isinstance(sub_slow, ResponseEnvelope)
    tid_slow = sub_slow.result["task"]["id"]
    time.sleep(0.1)
    estop = disp2.dispatch(RequestEnvelope(protocol_version="1.1", id="r_stop", method="agent.emergency_stop", params={"active": True, "reason": "panic"}))
    assert isinstance(estop, ResponseEnvelope)
    assert tid_slow in estop.result["cancelled_tasks"]

    done_slow = _wait_terminal(events2, tid_slow)
    assert done_slow is not None and done_slow.event == "task.cancelled"

    blocked = disp2.dispatch(RequestEnvelope(protocol_version="1.1", id="r_blk", method="agent.submit", params={"objective": "Should fail"}))
    assert not isinstance(blocked, ResponseEnvelope)
    assert blocked.error.code == "EMERGENCY_STOP_ACTIVE"

    db.close()
    db2.close()
