"""System status, process summary, and allowlisted application launcher tools (no arbitrary shell)."""

from __future__ import annotations

import ctypes
import ctypes.wintypes
import os
import platform
import shutil
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from nova.security.policy import (
    ALLOWED_APP_PROFILES,
    WorkspaceBoundaryError,
    resolve_safe_workspace_path,
)
from nova.tools.file_tools import (
    _norm_case_path,
    _open_existing_regular_file_fd,
    verify_directory_no_reparse,
)
from nova.tools.registry import ToolDefinition, ToolExecutionContext


class EmptySystemInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SystemStatsOutput(BaseModel):
    platform: str
    cpu_cores: int
    cpu_usage_percent: float | None = None
    ram_total_mb: int
    ram_used_mb: int
    ram_used_percent: float
    disk_total_gb: float
    disk_free_gb: float
    gpu_summary: str | None = None


class SystemProcessesInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    limit: int = Field(default=15, ge=1, le=50)


class ProcessEntry(BaseModel):
    name: str
    count: int
    sample_pid: int


class SystemProcessesOutput(BaseModel):
    total_processes: int
    processes: list[ProcessEntry]


class OpenApplicationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    app_name: Literal["notepad", "calc", "explorer"]
    target_path: str | None = Field(default=None, max_length=512)


class OpenApplicationOutput(BaseModel):
    app_name: str
    executable_path: str | None = None
    pid: int
    launched: bool


def _get_windows_trusted_dirs() -> dict[str, Path]:
    """Query OS Windows/System32/ProgramW6432 locations via Win32 APIs (never PATH or CWD)."""
    if sys.platform != "win32":
        return {}
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    sys_buf = ctypes.create_unicode_buffer(512)
    win_buf = ctypes.create_unicode_buffer(512)
    sys_len = k32.GetSystemDirectoryW(sys_buf, 512)
    win_len = k32.GetSystemWindowsDirectoryW(win_buf, 512)
    if sys_len == 0 or win_len == 0:
        raise WorkspaceBoundaryError("Failed to query trusted Windows system directories.")

    system_dir = verify_directory_no_reparse(Path(sys_buf.value), None)
    windows_dir = verify_directory_no_reparse(Path(win_buf.value), None)
    trusted: dict[str, Path] = {"system32": system_dir, "windows": windows_dir}

    # Derive Program Files on the OS system drive without trusting PATH.
    prog_files_env = os.environ.get("ProgramW6432") or os.environ.get("ProgramFiles")
    if prog_files_env:
        pf = Path(prog_files_env)
        if pf.is_absolute() and pf.exists() and pf.anchor.lower() == windows_dir.anchor.lower():
            try:
                trusted["program_files"] = verify_directory_no_reparse(pf, None)
            except (WorkspaceBoundaryError, OSError):
                pass
    return trusted


def _verify_trusted_binary(candidate: Path, trusted_dir: Path) -> Path:
    """Ensure candidate executable is a real non-reparse regular binary directly inside trusted_dir."""
    if sys.platform == "win32" and candidate.suffix.lower() != ".exe":
        raise WorkspaceBoundaryError(f"Refusing non-.exe executable '{candidate}'.")
    verify_directory_no_reparse(trusted_dir, None)
    fd, final_path = _open_existing_regular_file_fd(candidate, approved_roots=None)
    os.close(fd)
    if _norm_case_path(final_path.parent) != _norm_case_path(trusted_dir):
        raise WorkspaceBoundaryError(
            f"Executable '{final_path}' escapes trusted directory '{trusted_dir}'."
        )
    if not os.access(final_path, os.X_OK):
        raise WorkspaceBoundaryError(f"Executable '{final_path}' is not runnable.")
    return final_path


def resolve_trusted_desktop_executable(app_name: str) -> Path:
    """Resolve an allowlisted desktop application strictly from OS-trusted locations."""
    profile = ALLOWED_APP_PROFILES.get(app_name)
    if profile is None:
        raise WorkspaceBoundaryError(f"Application '{app_name}' is not allowlisted.")

    if sys.platform != "win32":
        raise WorkspaceBoundaryError(
            f"Application '{app_name}' cannot be resolved on non-Windows host without platform allowlist."
        )

    trusted_dirs = _get_windows_trusted_dirs()
    root_key = str(profile["trusted_root"])
    exe_name = str(profile["executable_name"])
    trusted_dir = trusted_dirs.get(root_key)
    if trusted_dir is None:
        raise WorkspaceBoundaryError(
            f"Trusted OS directory '{root_key}' for '{app_name}' could not be verified."
        )

    candidate = trusted_dir / exe_name
    try:
        return _verify_trusted_binary(candidate, trusted_dir)
    except (FileNotFoundError, OSError, WorkspaceBoundaryError) as exc:
        # Never fall back to CWD, PATH, or user-writable WindowsApps App Execution Aliases.
        raise WorkspaceBoundaryError(
            f"Trusted executable for '{app_name}' could not be verified at '{candidate}': {exc}"
        ) from exc


def _resolve_trusted_nvidia_smi() -> Path | None:
    if sys.platform != "win32":
        return None
    try:
        trusted_dirs = _get_windows_trusted_dirs()
    except (WorkspaceBoundaryError, OSError):
        return None
    candidates: list[tuple[Path, Path]] = []
    if "system32" in trusted_dirs:
        candidates.append((trusted_dirs["system32"] / "nvidia-smi.exe", trusted_dirs["system32"]))
    if "program_files" in trusted_dirs:
        nvsmi_dir = trusted_dirs["program_files"] / "NVIDIA Corporation" / "NVSMI"
        if nvsmi_dir.exists():
            candidates.append((nvsmi_dir / "nvidia-smi.exe", nvsmi_dir))
    for cand, parent in candidates:
        try:
            return _verify_trusted_binary(cand, parent)
        except (FileNotFoundError, OSError, WorkspaceBoundaryError):
            continue
    return None


def _windows_ram_stats() -> tuple[int, int, float]:
    class _MemoryStatusEx(ctypes.Structure):
        _fields_ = [
            ("dwLength", ctypes.wintypes.DWORD),
            ("dwMemoryLoad", ctypes.wintypes.DWORD),
            ("ullTotalPhys", ctypes.c_uint64),
            ("ullAvailPhys", ctypes.c_uint64),
            ("ullTotalPageFile", ctypes.c_uint64),
            ("ullAvailPageFile", ctypes.c_uint64),
            ("ullTotalVirtual", ctypes.c_uint64),
            ("ullAvailVirtual", ctypes.c_uint64),
            ("ullAvailExtendedVirtual", ctypes.c_uint64),
        ]

    status = _MemoryStatusEx()
    status.dwLength = ctypes.sizeof(_MemoryStatusEx)
    if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        total_mb = int(status.ullTotalPhys // (1024 * 1024))
        used_mb = int((status.ullTotalPhys - status.ullAvailPhys) // (1024 * 1024))
        return total_mb, used_mb, float(status.dwMemoryLoad)
    return 0, 0, 0.0


def _windows_cpu_percent() -> float | None:
    def _times() -> tuple[int, int, int] | None:
        idle = ctypes.wintypes.FILETIME()
        kernel = ctypes.wintypes.FILETIME()
        user = ctypes.wintypes.FILETIME()
        if not ctypes.windll.kernel32.GetSystemTimes(
            ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)
        ):
            return None
        to_int = lambda ft: (ft.dwHighDateTime << 32) | ft.dwLowDateTime
        return to_int(idle), to_int(kernel), to_int(user)

    t1 = _times()
    if t1 is None:
        return None
    time.sleep(0.15)
    t2 = _times()
    if t2 is None:
        return None
    idle_d = t2[0] - t1[0]
    total_d = (t2[1] - t1[1]) + (t2[2] - t1[2])
    if total_d <= 0:
        return 0.0
    return round(max(0.0, min(100.0, (1.0 - (idle_d / total_d)) * 100.0)), 1)


def _gpu_summary() -> str | None:
    nvsmi = _resolve_trusted_nvidia_smi()
    if nvsmi is None:
        return None
    try:
        proc = subprocess.run(
            [
                str(nvsmi),
                "--query-gpu=name,memory.used,memory.total,utilization.gpu",
                "--format=csv,noheader,nounits",
            ],
            shell=False,
            capture_output=True,
            text=True,
            timeout=3.0,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return proc.stdout.strip().splitlines()[0][:180]
    except Exception:  # noqa: BLE001
        pass
    return None


def system_get_stats_handler(_args: EmptySystemInput, ctx: ToolExecutionContext) -> SystemStatsOutput:
    disk_target = str(ctx.approved_roots[0]) if ctx.approved_roots else os.getcwd()
    usage = shutil.disk_usage(disk_target)

    if sys.platform == "win32":
        ram_total, ram_used, ram_pct = _windows_ram_stats()
        cpu_pct = _windows_cpu_percent()
    else:
        ram_total, ram_used, ram_pct = 0, 0, 0.0
        cpu_pct = None

    return SystemStatsOutput(
        platform=f"{platform.system()} {platform.release()}",
        cpu_cores=os.cpu_count() or 1,
        cpu_usage_percent=cpu_pct,
        ram_total_mb=ram_total,
        ram_used_mb=ram_used,
        ram_used_percent=ram_pct,
        disk_total_gb=round(usage.total / (1024**3), 2),
        disk_free_gb=round(usage.free / (1024**3), 2),
        gpu_summary=_gpu_summary(),
    )


def system_get_processes_handler(
    args: SystemProcessesInput, _ctx: ToolExecutionContext
) -> SystemProcessesOutput:
    if sys.platform != "win32":
        return SystemProcessesOutput(total_processes=0, processes=[])

    TH32CS_SNAPPROCESS = 0x00000002

    class _ProcessEntry32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", ctypes.wintypes.DWORD),
            ("cntUsage", ctypes.wintypes.DWORD),
            ("th32ProcessID", ctypes.wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.c_size_t),
            ("th32ModuleID", ctypes.wintypes.DWORD),
            ("cntThreads", ctypes.wintypes.DWORD),
            ("th32ParentProcessID", ctypes.wintypes.DWORD),
            ("pcPriClassBase", ctypes.c_long),
            ("dwFlags", ctypes.wintypes.DWORD),
            ("szExeFile", ctypes.c_wchar * 260),
        ]

    kernel32 = ctypes.windll.kernel32
    snap = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
    if snap == INVALID_HANDLE_VALUE or not snap:
        return SystemProcessesOutput(total_processes=0, processes=[])

    counts: Counter[str] = Counter()
    sample_pids: dict[str, int] = {}
    total = 0
    try:
        entry = _ProcessEntry32W()
        entry.dwSize = ctypes.sizeof(_ProcessEntry32W)
        ok = kernel32.Process32FirstW(snap, ctypes.byref(entry))
        while ok:
            total += 1
            exe = entry.szExeFile
            counts[exe] += 1
            sample_pids.setdefault(exe, int(entry.th32ProcessID))
            ok = kernel32.Process32NextW(snap, ctypes.byref(entry))
    finally:
        kernel32.CloseHandle(snap)

    top = [
        ProcessEntry(name=name, count=count, sample_pid=sample_pids[name])
        for name, count in counts.most_common(args.limit)
    ]
    return SystemProcessesOutput(total_processes=total, processes=top)


def system_open_application_handler(
    args: OpenApplicationInput, ctx: ToolExecutionContext
) -> OpenApplicationOutput:
    profile = ALLOWED_APP_PROFILES.get(args.app_name)
    if profile is None:
        raise WorkspaceBoundaryError(f"Application '{args.app_name}' is not allowlisted.")

    exe_path = resolve_trusted_desktop_executable(args.app_name)
    cmd = [str(exe_path)]
    if args.target_path:
        if not profile.get("accepts_path"):
            raise WorkspaceBoundaryError(f"Application '{args.app_name}' does not accept path arguments.")
        resolved = resolve_safe_workspace_path(
            args.target_path, ctx.approved_roots, allow_nonexistent_leaf=False
        )
        cmd.append(str(resolved))

    proc = subprocess.Popen(cmd, shell=False)
    return OpenApplicationOutput(
        app_name=args.app_name,
        executable_path=str(exe_path),
        pid=proc.pid,
        launched=True,
    )


def build_system_tools() -> list[ToolDefinition]:
    return [
        ToolDefinition(
            name="system.get_stats",
            description="Read local CPU, RAM, disk, and GPU status summary cleanly without shell commands.",
            input_model=EmptySystemInput,
            output_model=SystemStatsOutput,
            permission_category="read_only",
            risk_level="low",
            handler=system_get_stats_handler,
            timeout_sec=6.0,
            idempotent=True,
            reversible=True,
        ),
        ToolDefinition(
            name="system.get_processes",
            description="Summarize running process names and counts safely without exposing command-line secrets.",
            input_model=SystemProcessesInput,
            output_model=SystemProcessesOutput,
            permission_category="read_only",
            risk_level="low",
            handler=system_get_processes_handler,
            timeout_sec=5.0,
            idempotent=True,
            reversible=True,
        ),
        ToolDefinition(
            name="system.open_application",
            description="Open an allowlisted desktop application (notepad, calc, explorer) with user approval.",
            input_model=OpenApplicationInput,
            output_model=OpenApplicationOutput,
            permission_category="execution",
            risk_level="medium",
            handler=system_open_application_handler,
            timeout_sec=5.0,
            idempotent=False,
            reversible=False,
            target_extractor=lambda a: f"{a.app_name}" + (f" ({a.target_path})" if a.target_path else ""),
            requires_explicit_approval=True,
        ),
    ]
