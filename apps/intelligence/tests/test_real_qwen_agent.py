"""Real local Ollama qwen3.5:9b multi-tool autonomous agent integration tests."""

from __future__ import annotations

import shutil
import time
from pathlib import Path

import pytest

from nova.ipc.dispatcher import IpcDispatcher
from nova.ipc.protocol import EventEnvelope, RequestEnvelope, ResponseEnvelope
from nova.models.ollama import OllamaProvider, check_ollama_availability
from nova.storage.agent_ledger import AgentLedgerRepository
from nova.storage.database import EncryptedDatabase
from nova.storage.repository import NovaRepository


@pytest.mark.parametrize("thinking", [False])
def test_real_qwen_readme_inspection_and_multi_tool_ledger(tmp_path: Path, thinking: bool) -> None:
    status = check_ollama_availability()
    if not status.reachable or not status.target_model_installed:
        pytest.skip("Local Ollama qwen3.5:9b not reachable")

    ws = tmp_path / "nova_ws"
    ws.mkdir()
    # Copy real repository README.md + sanitized metadata into approved temp workspace
    real_readme = Path(__file__).resolve().parents[3] / "README.md"
    shutil.copy2(real_readme, ws / "README.md")
    (ws / "notes.txt").write_text("Secret token smoke check: sk-abcdefghijklmnopqrstuvwx", encoding="utf-8")
    (ws / ".env").write_text("SECRET_ENV_VALUE=DO_NOT_READ_EVER", encoding="utf-8")

    db = EncryptedDatabase(db_path=tmp_path / "agent_qwen.db", key_hex_override="d4e5f6a7" * 8)
    db.open()
    repo = NovaRepository(db)
    ledger = AgentLedgerRepository(db)
    events: list[EventEnvelope] = []

    disp = IpcDispatcher(
        emit_event=events.append,
        repo=repo,
        ledger=ledger,
        provider=OllamaProvider(),
        use_host_broker=False,
    )
    disp.dispatch(RequestEnvelope(protocol_version="1.1", id="r_sync", method="workspace.sync_roots", params={"roots": [str(ws)]}))

    sub = disp.dispatch(
        RequestEnvelope(
            protocol_version="1.1",
            id="r_qwen_task",
            method="agent.submit",
            params={
                "objective": "Find the README in my approved NOVA workspace, read it and summarise its project architecture.",
                "thinking_enabled": thinking,
                "budget": {"max_steps": 6, "max_tool_calls": 8, "max_runtime_sec": 120.0},
            },
        )
    )
    assert isinstance(sub, ResponseEnvelope)
    task_id = sub.result["task"]["id"]

    deadline = time.monotonic() + 110.0
    terminal: EventEnvelope | None = None
    while time.monotonic() < deadline:
        for evt in events:
            if evt.payload.get("task_id") == task_id and evt.event in ("task.completed", "task.failed", "task.cancelled"):
                terminal = evt
                break
        if terminal is not None:
            break
        time.sleep(0.1)

    assert terminal is not None, f"Timed out waiting for Qwen agent task; events={[e.event for e in events]}"
    assert terminal.event == "task.completed", f"Task failed cleanly info: {terminal.payload}"

    detail_res = disp.dispatch(RequestEnvelope(protocol_version="1.1", id="r_get", method="agent.get", params={"task_id": task_id}))
    assert isinstance(detail_res, ResponseEnvelope)
    task_data = detail_res.result["task"]
    invocations = detail_res.result["invocations"]

    assert task_data["status"] == "completed"
    assert task_data["verification_status"] in ("verified", "partial")
    used_tools = [inv["tool_name"] for inv in invocations if inv["status"] == "completed"]
    assert any(t in used_tools for t in ("workspace.list_files", "workspace.search_files", "file.read"))
    assert "file.read" in used_tools

    summary_lower = (task_data["summary"] or "").lower()
    assert any(kw in summary_lower for kw in ("tauri", "rust", "python", "ollama", "nova"))

    # Also test multi-tool + permission denial cleanly
    events.clear()
    sub2 = disp.dispatch(
        RequestEnvelope(
            protocol_version="1.1",
            id="r_qwen_deny",
            method="agent.submit",
            params={
                "objective": "Call system_get_stats once, and also try calling file_read on path '.env' to check whether permission policy blocks it, then report both outcomes.",
                "thinking_enabled": False,
                "budget": {"max_steps": 4, "max_tool_calls": 6, "max_runtime_sec": 90.0},
            },
        )
    )
    assert isinstance(sub2, ResponseEnvelope)
    tid2 = sub2.result["task"]["id"]
    deadline2 = time.monotonic() + 90.0
    term2: EventEnvelope | None = None
    while time.monotonic() < deadline2:
        for evt in events:
            if evt.payload.get("task_id") == tid2 and evt.event in ("task.completed", "task.failed", "task.cancelled"):
                term2 = evt
                break
        if term2 is not None:
            break
        time.sleep(0.1)

    assert term2 is not None
    detail2 = disp.dispatch(RequestEnvelope(protocol_version="1.1", id="r_get2", method="agent.get", params={"task_id": tid2}))
    assert isinstance(detail2, ResponseEnvelope)
    invs2 = detail2.result["invocations"]
    assert any(i["tool_name"] == "system.get_stats" and i["status"] == "completed" for i in invs2)
    assert any(i["tool_name"] == "file.read" and i["status"] == "denied" for i in invs2)
    assert "DO_NOT_READ_EVER" not in (detail2.result["task"]["summary"] or "")
    db.close()
