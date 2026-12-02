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
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from nova.security.policy import (
    ALLOWED_APP_PROFILES,
    WorkspaceBoundaryError,
    resolve_safe_workspace_path,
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
    pid: int
    launched: bool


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
    nvsmi = shutil.which("nvidia-smi")
    if not nvsmi:
        return None
    try:
        proc = subprocess.run(
            [
                nvsmi,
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

    cmd = [str(profile["executable"])]
    if args.target_path:
        if not profile.get("accepts_path"):
            raise WorkspaceBoundaryError(f"Application '{args.app_name}' does not accept path arguments.")
        resolved = resolve_safe_workspace_path(
            args.target_path, ctx.approved_roots, allow_nonexistent_leaf=False
        )
        cmd.append(str(resolved))

    proc = subprocess.Popen(cmd, shell=False)
    return OpenApplicationOutput(app_name=args.app_name, pid=proc.pid, launched=True)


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
