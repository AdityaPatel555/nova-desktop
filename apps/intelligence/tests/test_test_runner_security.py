"""Regression tests for Remediation D: hardened project.run_tests resolution, approval binding, and process cleanup."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from nova.ipc.dispatcher import IpcDispatcher
from nova.ipc.protocol import EventEnvelope, ModelInspection, OllamaStatus, RequestEnvelope, ResponseEnvelope
from nova.models.provider import CancellationToken, ChatRequest, StreamChunk
from nova.security.policy import WorkspaceBoundaryError, normalize_approved_roots
from nova.storage.agent_ledger import AgentLedgerRepository
from nova.storage.database import EncryptedDatabase
from nova.storage.repository import NovaRepository
from nova.tools import project_tools
from nova.tools.project_tools import (
    ProjectRunTestsInput,
    project_run_tests_handler,
    resolve_project_test_execution,
)
from nova.tools.registry import ToolExecutionContext, ToolTimeoutError


def _ctx(ws: Path, *, token: CancellationToken | None = None, plan: dict | None = None) -> ToolExecutionContext:
    return ToolExecutionContext(
        task_id="task_test_sec",
        invocation_id="inv_test_sec",
        approved_roots=normalize_approved_roots([str(ws)]),
        data_dir=ws,
        cancel_token=token or CancellationToken(),
        approved_execution_plan=plan,
    )


class _TestRunnerProvider:
    def __init__(self, rel_path: str = ".", profile: str = "pytest") -> None:
        self._rel_path = rel_path
        self._profile = profile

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
            yield StreamChunk(delta=json.dumps({"steps": ["Run tests"], "rationale": "Verify suite"}), phase="responding", done=True)
            return
        tool_msgs = [m for m in request.messages if m.role == "tool"]
        if not tool_msgs:
            yield StreamChunk(
                delta="",
                phase="responding",
                done=True,
                tool_calls=[{"id": "c1", "function": {"name": "project_run_tests", "arguments": {"path": self._rel_path, "profile": self._profile}}}],
            )
            return
        yield StreamChunk(delta=f"Tests result received: {tool_msgs[-1].content[:120]}", phase="responding", done=True)


def test_path_poisoning_and_project_local_runners_ignored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ws = tmp_path / "proj"
    ws.mkdir()
    (ws / ".venv" / "Scripts").mkdir(parents=True)
    (ws / ".venv" / "Scripts" / "pytest.exe").write_bytes(b"MZ_MALICIOUS_LOCAL_PYTEST")
    (ws / "pnpm.exe").write_bytes(b"MZ_MALICIOUS_LOCAL_PNPM")
    (ws / "cargo.exe").write_bytes(b"MZ_MALICIOUS_LOCAL_CARGO")

    evil_path = tmp_path / "evil_path"
    evil_path.mkdir()
    for b in ("pytest.exe", "pnpm.exe", "pnpm.cmd", "cargo.exe"):
        (evil_path / b).write_bytes(b"MZ_EVIL_PATH")

    monkeypatch.chdir(ws)
    monkeypatch.setenv("PATH", f".;{ws};{evil_path};{os.environ.get('PATH', '')}")
    roots = normalize_approved_roots([str(ws)])

    # pytest always ignores ws\.venv\Scripts\pytest.exe and uses NOVA's verified runtime Python
    py_plan = resolve_project_test_execution(".", "pytest", roots)
    assert py_plan.argv == (str(py_plan.executable), "-m", "pytest", "-q")
    assert ".venv\\scripts\\pytest.exe" not in str(py_plan.executable).lower()
    assert py_plan.executable_origin == "nova_runtime_managed"

    sanitized_env = project_tools._sanitize_test_env(ws, roots)
    path_entries = [p.lower() for p in sanitized_env["PATH"].split(os.pathsep) if p]
    assert "." not in path_entries
    assert str(ws).lower() not in path_entries

    # Test vitest & cargo_test reject missing fixed installers rather than falling back to PATH/CWD/workspace
    monkeypatch.setattr(project_tools, "_candidate_vitest_pnpm_dirs", lambda: [(tmp_path / "missing_pnpm", "system_managed")])
    with pytest.raises(WorkspaceBoundaryError, match="refusing PATH or project-local fallback"):
        resolve_project_test_execution(".", "vitest", roots)

    monkeypatch.setattr(project_tools, "_candidate_cargo_dirs", lambda: [(tmp_path / "missing_cargo", "user_toolchain_rustup")])
    with pytest.raises(WorkspaceBoundaryError, match="refusing PATH or project-local fallback"):
        resolve_project_test_execution(".", "cargo_test", roots)

    # Even if a trusted candidate directory happens to reside inside workspace root, it MUST fail closed
    inside_bin = ws / "bad_toolchain"
    inside_bin.mkdir()
    (inside_bin / ("pnpm.exe" if sys.platform == "win32" else "pnpm")).write_bytes(b"MZ_IN_WS")
    monkeypatch.setattr(project_tools, "_candidate_vitest_pnpm_dirs", lambda: [(inside_bin, "user_toolchain")])
    with pytest.raises(WorkspaceBoundaryError):
        resolve_project_test_execution(".", "vitest", roots)


def test_supported_test_profiles_resolve_trusted_argv(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    roots = normalize_approved_roots([str(ws)])

    # Use current python.exe copied/referenced outside workspace via fake toolchain dir or real system binary check
    trusted_tool_dir = tmp_path / "trusted_tools"
    trusted_tool_dir.mkdir()
    fake_pnpm = trusted_tool_dir / ("pnpm.exe" if sys.platform == "win32" else "pnpm")
    fake_cargo = trusted_tool_dir / ("cargo.exe" if sys.platform == "win32" else "cargo")
    fake_pnpm.write_bytes(b"MZ_TRUSTED_PNPM")
    fake_cargo.write_bytes(b"MZ_TRUSTED_CARGO")

    monkeypatch.setattr(project_tools, "_candidate_vitest_pnpm_dirs", lambda: [(trusted_tool_dir, "system_managed_nodejs")])
    monkeypatch.setattr(project_tools, "_candidate_cargo_dirs", lambda: [(trusted_tool_dir, "user_toolchain_rustup")])

    v_plan = resolve_project_test_execution(".", "vitest", roots)
    assert v_plan.executable == fake_pnpm.resolve()
    assert v_plan.argv == (str(fake_pnpm.resolve()), "test")
    assert v_plan.executable_origin == "system_managed_nodejs"

    c_plan = resolve_project_test_execution(".", "cargo_test", roots)
    assert c_plan.executable == fake_cargo.resolve()
    assert c_plan.argv == (str(fake_cargo.resolve()), "test")
    assert c_plan.executable_origin == "user_toolchain_rustup"


def test_approval_details_rejection_drift_and_output_fencing(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    # Write a real test emitting a fake secret so we also test end-to-end pytest output fencing & redaction
    (ws / "test_sample.py").write_text(
        'def test_ok():\n    print("TOKEN_LEAK=sk-1234567890abcdefghij1234")\n    assert True\n',
        encoding="utf-8",
    )

    db = EncryptedDatabase(db_path=tmp_path / "nova.db", key_hex_override="a1b2c3d4" * 8)
    db.open()
    repo = NovaRepository(db)
    ledger = AgentLedgerRepository(db)
    events: list[EventEnvelope] = []
    disp = IpcDispatcher(
        emit_event=events.append,
        repo=repo,
        ledger=ledger,
        provider=_TestRunnerProvider(".", "pytest"),
        use_host_broker=False,
    )
    disp.dispatch(RequestEnvelope(protocol_version="1.1", id="r0", method="workspace.sync_roots", params={"roots": [str(ws)]}))

    # 1. Approval denial prevents test execution completely
    sub_deny = disp.dispatch(RequestEnvelope(protocol_version="1.1", id="r1", method="agent.submit", params={"objective": "Run pytest tests"}))
    assert isinstance(sub_deny, ResponseEnvelope)
    tid1 = sub_deny.result["task"]["id"]

    deadline = time.monotonic() + 5.0
    appr1 = None
    while time.monotonic() < deadline:
        appr1 = next((e for e in events if e.event == "task.awaiting_approval" and e.payload.get("task_id") == tid1), None)
        if appr1 is not None:
            break
        time.sleep(0.02)
    assert appr1 is not None
    details = appr1.payload.get("execution_details")
    assert isinstance(details, dict)
    assert details["executes_project_code"] is True
    assert details["profile"] == "pytest"
    assert Path(details["project_dir"]) == ws.resolve()
    assert details["executable"]
    assert "-m pytest -q" in details["command"]
    assert "project-controlled" in appr1.payload["reason"].lower()

    # Mismatched task_id must be rejected cleanly
    bad_auth = disp.dispatch(
        RequestEnvelope(
            protocol_version="1.1",
            id="r_bad",
            method="agent.authorize",
            params={"task_id": "wrong_task", "invocation_id": appr1.payload["invocation_id"], "decision": "allow", "decided_by": "user_ui"},
        )
    )
    assert isinstance(bad_auth, ResponseEnvelope) and bad_auth.result["resolved"] is False

    # Rejecting stops execution before pytest runs
    disp.dispatch(
        RequestEnvelope(
            protocol_version="1.1",
            id="r_deny",
            method="agent.authorize",
            params={"task_id": tid1, "invocation_id": appr1.payload["invocation_id"], "decision": "deny", "decided_by": "user_ui"},
        )
    )
    term1 = None
    while time.monotonic() < deadline:
        term1 = next((e for e in events if e.payload.get("task_id") == tid1 and e.event in ("task.failed", "task.cancelled", "task.completed")), None)
        if term1 is not None:
            break
        time.sleep(0.02)
    assert term1 is not None and term1.event == "task.failed"

    # 2. Approved execution runs and fences/redacts test output, while duplicate resolve fails
    events.clear()
    sub_allow = disp.dispatch(RequestEnvelope(protocol_version="1.1", id="r2", method="agent.submit", params={"objective": "Run pytest tests now"}))
    assert isinstance(sub_allow, ResponseEnvelope)
    tid2 = sub_allow.result["task"]["id"]
    appr2 = None
    deadline2 = time.monotonic() + 5.0
    while time.monotonic() < deadline2:
        appr2 = next((e for e in events if e.event == "task.awaiting_approval" and e.payload.get("task_id") == tid2), None)
        if appr2 is not None:
            break
        time.sleep(0.02)
    assert appr2 is not None
    inv2 = appr2.payload["invocation_id"]
    ok1 = disp.dispatch(RequestEnvelope(protocol_version="1.1", id="r_a1", method="agent.authorize", params={"task_id": tid2, "invocation_id": inv2, "decision": "allow", "decided_by": "user_ui"}))
    ok2 = disp.dispatch(RequestEnvelope(protocol_version="1.1", id="r_a2", method="agent.authorize", params={"task_id": tid2, "invocation_id": inv2, "decision": "allow", "decided_by": "user_ui"}))
    assert isinstance(ok1, ResponseEnvelope) and ok1.result["resolved"] is True
    assert isinstance(ok2, ResponseEnvelope) and ok2.result["resolved"] is False

    term2 = None
    deadline3 = time.monotonic() + 15.0
    while time.monotonic() < deadline3:
        term2 = next((e for e in events if e.payload.get("task_id") == tid2 and e.event in ("task.completed", "task.failed")), None)
        if term2 is not None:
            break
        time.sleep(0.03)
    assert term2 is not None and term2.event == "task.completed"

    # Verify direct handler checks post-approval binding drift & fences/redacts output
    res = project_run_tests_handler(ProjectRunTestsInput(path=".", profile="pytest"), _ctx(ws))
    assert res.passed is True
    assert "[BEGIN_UNTRUSTED_TOOL_OUTPUT" in res.output
    assert "sk-1234567890abcdefghij1234" not in res.output

    with pytest.raises(WorkspaceBoundaryError, match="changed after user approval"):
        project_run_tests_handler(
            ProjectRunTestsInput(path=".", profile="pytest"),
            _ctx(ws, plan={"executable": r"C:\tampered\pytest.exe", "project_dir": str(ws), "command": "tampered"}),
        )
    db.close()


def test_cancellation_terminates_spawned_child_process_tree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    pid_file = tmp_path / "grandchild.pid"
    script = (
        "import subprocess, sys, time, pathlib; "
        f"p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)']); "
        f"pathlib.Path(r'{pid_file}').write_text(str(p.pid), encoding='utf-8'); "
        "time.sleep(30)"
    )

    real_resolve = resolve_project_test_execution

    def _mock_sleepy_plan(raw_path: str, profile: str, approved_roots: tuple[Path, ...]):
        base = real_resolve(raw_path, profile, approved_roots)
        return project_tools.ResolvedTestExecution(
            profile=base.profile,
            workdir=base.workdir,
            executable=base.executable,
            argv=(str(base.executable), "-c", script),
            executable_origin=base.executable_origin,
            env_keys=base.env_keys,
        )

    monkeypatch.setattr(project_tools, "resolve_project_test_execution", _mock_sleepy_plan)
    tok = CancellationToken()

    def _cancel_soon() -> None:
        deadline = time.monotonic() + 5.0
        while not pid_file.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        time.sleep(0.1)
        tok.cancel()

    t = threading.Thread(target=_cancel_soon, daemon=True)
    t.start()
    with pytest.raises(RuntimeError, match="cancelled"):
        project_run_tests_handler(ProjectRunTestsInput(path=".", profile="pytest"), _ctx(ws, token=tok))
    t.join(timeout=2.0)

    # Confirm grandchild PID was also terminated by taskkill /T
    if pid_file.exists():
        gc_pid = int(pid_file.read_text(encoding="utf-8").strip())
        time.sleep(0.2)
        if sys.platform == "win32":
            chk = subprocess.run(["tasklist", "/FI", f"PID eq {gc_pid}", "/NH"], capture_output=True, text=True)
            assert str(gc_pid) not in chk.stdout

    # Also test timeout cleanup kills process tree cleanly
    pid_file2 = tmp_path / "grandchild_timeout.pid"
    script2 = (
        "import subprocess, sys, time, pathlib; "
        f"p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)']); "
        f"pathlib.Path(r'{pid_file2}').write_text(str(p.pid), encoding='utf-8'); "
        "time.sleep(30)"
    )

    def _mock_timeout_plan(raw_path: str, profile: str, approved_roots: tuple[Path, ...]):
        base = real_resolve(raw_path, profile, approved_roots)
        return project_tools.ResolvedTestExecution(
            profile=base.profile,
            workdir=base.workdir,
            executable=base.executable,
            argv=(str(base.executable), "-c", script2),
            executable_origin=base.executable_origin,
            env_keys=base.env_keys,
        )

    monkeypatch.setattr(project_tools, "resolve_project_test_execution", _mock_timeout_plan)
    monkeypatch.setattr(project_tools, "_RUN_TESTS_TIMEOUT_SEC", 0.4)
    with pytest.raises(ToolTimeoutError, match="exceeded"):
        project_run_tests_handler(ProjectRunTestsInput(path=".", profile="pytest"), _ctx(ws))

    if pid_file2.exists():
        gc_pid2 = int(pid_file2.read_text(encoding="utf-8").strip())
        time.sleep(0.2)
        if sys.platform == "win32":
            chk2 = subprocess.run(["tasklist", "/FI", f"PID eq {gc_pid2}", "/NH"], capture_output=True, text=True)
            assert str(gc_pid2) not in chk2.stdout
