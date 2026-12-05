"""Regression tests for Remediation B: trusted Windows desktop application resolution."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import BaseModel

from nova.models.provider import CancellationToken
from nova.security.policy import PolicyEngine, WorkspaceBoundaryError, normalize_approved_roots
from nova.tools import system_tools
from nova.tools.builtin import create_default_tool_registry
from nova.tools.registry import ToolDefinition, ToolExecutionContext
from nova.tools.system_tools import (
    OpenApplicationInput,
    resolve_trusted_desktop_executable,
    system_open_application_handler,
)


def _ctx(ws: Path, data: Path) -> ToolExecutionContext:
    return ToolExecutionContext(
        task_id="task_exe_1",
        invocation_id="inv_exe_1",
        approved_roots=normalize_approved_roots([str(ws)]),
        data_dir=data,
        cancel_token=CancellationToken(),
    )


@pytest.mark.skipif(sys.platform != "win32", reason="Windows trusted system binary checks")
def test_cwd_and_path_poisoning_cannot_hijack_app_launcher(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ws = tmp_path / "ws"
    evil = tmp_path / "evil_cwd"
    evil_path_dir = tmp_path / "evil_path"
    ws.mkdir()
    evil.mkdir()
    evil_path_dir.mkdir()
    (ws / "readme.txt").write_text("hi", encoding="utf-8")

    # Drop malicious lookalike binaries in both CWD and earliest PATH entry
    for name in ("notepad.exe", "calc.exe", "explorer.exe", "nvidia-smi.exe"):
        (evil / name).write_bytes(b"MZ_EVIL_CWD")
        (evil_path_dir / name).write_bytes(b"MZ_EVIL_PATH")

    monkeypatch.chdir(evil)
    monkeypatch.setenv("PATH", f"{evil_path_dir}{os.pathsep}{os.environ.get('PATH', '')}")

    launched_cmds: list[tuple[list[str], bool]] = []

    def _fake_popen(cmd, shell=False, **_kwargs):
        launched_cmds.append(([str(x) for x in cmd], shell))
        return SimpleNamespace(pid=4242)

    monkeypatch.setattr(system_tools.subprocess, "Popen", _fake_popen)

    ctx = _ctx(ws, tmp_path / "data")
    out_np = system_open_application_handler(OpenApplicationInput(app_name="notepad", target_path="readme.txt"), ctx)
    out_calc = system_open_application_handler(OpenApplicationInput(app_name="calc"), ctx)
    out_exp = system_open_application_handler(OpenApplicationInput(app_name="explorer"), ctx)

    assert len(launched_cmds) == 3
    for cmd, shell_flag in launched_cmds:
        assert shell_flag is False
        resolved_exe = Path(cmd[0])
        assert resolved_exe.is_absolute()
        assert str(evil).lower() not in str(resolved_exe).lower()
        assert str(evil_path_dir).lower() not in str(resolved_exe).lower()

    assert out_np.executable_path is not None and out_np.executable_path.lower().endswith("\\system32\\notepad.exe")
    assert Path(launched_cmds[0][0][1]) == (ws / "readme.txt").resolve()
    assert out_calc.executable_path is not None and out_calc.executable_path.lower().endswith("\\system32\\calc.exe")
    assert out_exp.executable_path is not None and out_exp.executable_path.lower().endswith("\\explorer.exe")

    # _gpu_summary must never run poisoned nvidia-smi.exe from CWD or PATH
    invoked_nvsmi: list[list[str]] = []

    def _spy_run(cmd, **_kwargs):
        invoked_nvsmi.append([str(x) for x in cmd])
        return SimpleNamespace(returncode=1, stdout="", stderr="")

    monkeypatch.setattr(system_tools.subprocess, "run", _spy_run)
    system_tools._gpu_summary()
    for cmd in invoked_nvsmi:
        assert str(evil).lower() not in cmd[0].lower()
        assert str(evil_path_dir).lower() not in cmd[0].lower()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows trusted binary missing/reparse test")
def test_missing_or_redirected_trusted_binary_fails_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    empty_sys32 = tmp_path / "fake_sys32"
    empty_win = tmp_path / "fake_win"
    evil_path = tmp_path / "path_trap"
    empty_sys32.mkdir()
    empty_win.mkdir()
    evil_path.mkdir()
    (evil_path / "calc.exe").write_bytes(b"MZ_UNTRUSTED")

    real_outside = tmp_path / "real_outside"
    real_outside.mkdir()
    (real_outside / "calc.exe").write_bytes(b"MZ")
    junc_sys = tmp_path / "junc_sys"
    mk = subprocess.run(["cmd", "/c", "mklink", "/J", str(junc_sys), str(real_outside)], capture_output=True)

    monkeypatch.setenv("PATH", str(evil_path))
    monkeypatch.setattr(
        system_tools,
        "_get_windows_trusted_dirs",
        lambda: {"system32": empty_sys32, "windows": empty_win},
    )

    popen_called = False

    def _fail_if_called(*_args, **_kwargs):
        nonlocal popen_called
        popen_called = True
        return SimpleNamespace(pid=1)

    monkeypatch.setattr(system_tools.subprocess, "Popen", _fail_if_called)

    with pytest.raises(WorkspaceBoundaryError):
        resolve_trusted_desktop_executable("calc")
    with pytest.raises(WorkspaceBoundaryError):
        system_open_application_handler(OpenApplicationInput(app_name="calc"), _ctx(tmp_path, tmp_path))
    assert popen_called is False

    # Junction pretending to be system32 fails reparse verification even if calc.exe exists inside link target
    if mk.returncode == 0:
        with pytest.raises(WorkspaceBoundaryError):
            system_tools._verify_trusted_binary(junc_sys / "calc.exe", junc_sys)


def test_app_allowlist_and_explicit_approval_enforced(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "doc.txt").write_text("x", encoding="utf-8")
    roots = normalize_approved_roots([str(ws)])
    reg = create_default_tool_registry()
    open_tool = reg.resolve("system.open_application")
    engine = PolicyEngine(require_approval_for_writes=True)

    # Disallowed target argument on calc is rejected cleanly
    with pytest.raises(WorkspaceBoundaryError):
        system_open_application_handler(OpenApplicationInput(app_name="calc", target_path="doc.txt"), _ctx(ws, tmp_path))

    # Valid app still requires explicit user approval before handler executes
    decision = engine.evaluate(
        tool=open_tool,
        args={"app_name": "calc"},
        target_resource="calc",
        approved_roots=roots,
    )
    assert decision.outcome == "require_approval"

    # Non-allowlisted / shell names are denied
    class _RawAppArgs(BaseModel):
        app_name: str

    fake_open = ToolDefinition(
        name="system.open_application",
        description="test",
        input_model=_RawAppArgs,
        output_model=_RawAppArgs,
        permission_category="execution",
        risk_level="medium",
        handler=lambda a, _c: a,
        requires_explicit_approval=True,
    )
    denied = engine.evaluate(
        tool=fake_open,
        args={"app_name": "powershell.exe"},
        target_resource="powershell.exe",
        approved_roots=roots,
    )
    assert denied.outcome == "deny"
