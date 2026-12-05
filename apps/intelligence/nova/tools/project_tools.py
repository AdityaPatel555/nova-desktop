"""Project metadata detection and strictly allowlisted test runner tools."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from nova.security.policy import (
    ALLOWED_TEST_PROFILES,
    WorkspaceBoundaryError,
    fence_untrusted_content,
    resolve_safe_workspace_path,
)
from nova.tools.file_tools import (
    _norm_case_path,
    _open_existing_regular_file_fd,
    _read_fd_bounded,
    verify_directory_no_reparse,
)
from nova.tools.registry import ToolDefinition, ToolExecutionContext, ToolTimeoutError

_NOVA_RUNTIME_PYTHON = Path(os.path.realpath(sys.executable))
_ALLOWED_ENV_KEYS = ("SYSTEMROOT", "WINDIR", "TEMP", "TMP", "USERPROFILE", "HOME", "PATHEXT", "PATH")
_RUN_TESTS_TIMEOUT_SEC = 45.0


class ProjectDetectInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(default=".", max_length=512)


class ProjectDetectOutput(BaseModel):
    root_path: str
    project_name: str | None = None
    stacks: list[str]
    manifests: list[str]
    has_readme: bool
    has_git: bool
    metadata: dict[str, Any]


class ProjectRunTestsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(default=".", max_length=512)
    profile: Literal["pytest", "vitest", "cargo_test"]


class ProjectRunTestsOutput(BaseModel):
    workdir: str
    profile: str
    executable: str | None = None
    command: str | None = None
    exit_code: int
    passed: bool
    output: str


@dataclass(frozen=True)
class ResolvedTestExecution:
    profile: str
    workdir: Path
    executable: Path
    argv: tuple[str, ...]
    executable_origin: str
    env_keys: tuple[str, ...]

    def to_approval_details(self) -> dict[str, Any]:
        return {
            "executes_project_code": True,
            "warning": (
                "Running this test suite executes project-controlled test scripts and code "
                "inside the target workspace directory."
            ),
            "profile": self.profile,
            "project_dir": str(self.workdir),
            "executable": str(self.executable),
            "command": " ".join(self.argv),
            "executable_origin": self.executable_origin,
            "env_keys": list(self.env_keys),
        }


def _resolve_dir(raw_path: str, ctx: ToolExecutionContext) -> Path:
    resolved = resolve_safe_workspace_path(raw_path, ctx.approved_roots, allow_nonexistent_leaf=False)
    target_dir = resolved.parent if not resolved.is_dir() else resolved
    return verify_directory_no_reparse(target_dir, ctx.approved_roots)


def _is_under_any(path: Path, roots: tuple[Path, ...]) -> bool:
    norm_p = _norm_case_path(path)
    for root in roots:
        norm_r = _norm_case_path(root)
        if norm_p == norm_r or norm_p.startswith(norm_r.rstrip("\\/") + os.sep):
            return True
    return False


def _verify_test_runner_binary(
    candidate: Path,
    *,
    trusted_dir: Path,
    forbidden_roots: tuple[Path, ...],
    allow_runtime_python: bool = False,
) -> Path:
    if sys.platform == "win32" and candidate.suffix.lower() != ".exe":
        raise WorkspaceBoundaryError(f"Refusing non-.exe test runner '{candidate}'.")
    verify_directory_no_reparse(trusted_dir, None)
    fd, final_path = _open_existing_regular_file_fd(candidate, approved_roots=None)
    os.close(fd)
    if _norm_case_path(final_path.parent) != _norm_case_path(trusted_dir):
        raise WorkspaceBoundaryError(f"Test runner '{final_path}' escaped expected directory '{trusted_dir}'.")
    if not allow_runtime_python and _is_under_any(final_path, forbidden_roots):
        raise WorkspaceBoundaryError(
            f"Refusing project-controlled test runner binary inside workspace: '{final_path}'."
        )
    if not os.access(final_path, os.X_OK):
        raise WorkspaceBoundaryError(f"Test runner '{final_path}' is not executable.")
    return final_path


def _sanitize_test_env(workdir: Path, approved_roots: tuple[Path, ...]) -> dict[str, str]:
    forbidden = (workdir, *approved_roots)
    env: dict[str, str] = {}
    for k, v in os.environ.items():
        upper = k.upper()
        if upper not in _ALLOWED_ENV_KEYS:
            continue
        if upper == "PATH":
            kept: list[str] = []
            for item in v.split(os.pathsep):
                cleaned = item.strip().strip('"')
                if not cleaned or cleaned in (".", ".."):
                    continue
                p = Path(cleaned)
                if not p.is_absolute():
                    continue
                if _is_under_any(p, forbidden):
                    continue
                kept.append(cleaned)
            env[k] = os.pathsep.join(kept)
        else:
            env[k] = v
    return env


def _candidate_vitest_pnpm_dirs() -> list[tuple[Path, str]]:
    out: list[tuple[Path, str]] = []
    if sys.platform == "win32":
        pf = os.environ.get("ProgramW6432") or os.environ.get("ProgramFiles") or ""
        if pf:
            out.append((Path(pf) / "nodejs", "system_managed_nodejs"))
        local_app = os.environ.get("LOCALAPPDATA") or ""
        if local_app:
            out.append((Path(local_app) / "pnpm", "user_toolchain_managed"))
        app_data = os.environ.get("APPDATA") or ""
        if app_data:
            out.append((Path(app_data) / "npm" / "node_modules" / "pnpm", "user_toolchain_managed"))
    else:
        out.extend(
            [
                (Path("/usr/local/bin"), "system_managed"),
                (Path("/usr/bin"), "system_managed"),
            ]
        )
    return out


def _candidate_cargo_dirs() -> list[tuple[Path, str]]:
    out: list[tuple[Path, str]] = [(Path.home() / ".cargo" / "bin", "user_toolchain_rustup")]
    if sys.platform == "win32":
        pf = os.environ.get("ProgramW6432") or os.environ.get("ProgramFiles") or ""
        if pf:
            out.append((Path(pf) / "Rust" / "bin", "system_managed_rust"))
    else:
        out.extend([(Path("/usr/local/bin"), "system_managed"), (Path("/usr/bin"), "system_managed")])
    return out


def resolve_project_test_execution(
    raw_path: str,
    profile: str,
    approved_roots: tuple[Path, ...],
) -> ResolvedTestExecution:
    """Resolve trusted test executable, exact argv, workdir, and env metadata without PATH lookup."""
    resolved_dir = resolve_safe_workspace_path(raw_path, approved_roots, allow_nonexistent_leaf=False)
    workdir = resolved_dir.parent if not resolved_dir.is_dir() else resolved_dir
    workdir = verify_directory_no_reparse(workdir, approved_roots)

    prof = profile.strip().lower()
    if prof not in ALLOWED_TEST_PROFILES:
        raise WorkspaceBoundaryError(f"Test profile '{prof}' is not allowlisted.")

    forbidden_roots = (workdir, *approved_roots)
    sanitized_env = _sanitize_test_env(workdir, approved_roots)
    env_keys = tuple(sorted(sanitized_env.keys()))

    if prof == "pytest":
        # Strictly run NOVA's own verified runtime Python (-m pytest), NEVER project-local .venv binaries.
        py_exe = _verify_test_runner_binary(
            _NOVA_RUNTIME_PYTHON,
            trusted_dir=_NOVA_RUNTIME_PYTHON.parent,
            forbidden_roots=forbidden_roots,
            allow_runtime_python=True,
        )
        return ResolvedTestExecution(
            profile=prof,
            workdir=workdir,
            executable=py_exe,
            argv=(str(py_exe), "-m", "pytest", "-q"),
            executable_origin="nova_runtime_managed",
            env_keys=env_keys,
        )

    if prof == "vitest":
        exe_name = "pnpm.exe" if sys.platform == "win32" else "pnpm"
        for parent_dir, origin in _candidate_vitest_pnpm_dirs():
            cand = parent_dir / exe_name
            if not cand.exists():
                continue
            try:
                verified = _verify_test_runner_binary(
                    cand,
                    trusted_dir=parent_dir,
                    forbidden_roots=forbidden_roots,
                    allow_runtime_python=False,
                )
                return ResolvedTestExecution(
                    profile=prof,
                    workdir=workdir,
                    executable=verified,
                    argv=(str(verified), "test"),
                    executable_origin=origin,
                    env_keys=env_keys,
                )
            except (WorkspaceBoundaryError, OSError):
                continue
        raise WorkspaceBoundaryError(
            "Trusted pnpm executable could not be resolved from fixed installation directories; refusing PATH or project-local fallback."
        )

    if prof == "cargo_test":
        exe_name = "cargo.exe" if sys.platform == "win32" else "cargo"
        for parent_dir, origin in _candidate_cargo_dirs():
            cand = parent_dir / exe_name
            if not cand.exists():
                continue
            try:
                verified = _verify_test_runner_binary(
                    cand,
                    trusted_dir=parent_dir,
                    forbidden_roots=forbidden_roots,
                    allow_runtime_python=False,
                )
                return ResolvedTestExecution(
                    profile=prof,
                    workdir=workdir,
                    executable=verified,
                    argv=(str(verified), "test"),
                    executable_origin=origin,
                    env_keys=env_keys,
                )
            except (WorkspaceBoundaryError, OSError):
                continue
        raise WorkspaceBoundaryError(
            "Trusted cargo executable could not be resolved from fixed toolchain directories; refusing PATH or project-local fallback."
        )

    raise WorkspaceBoundaryError(f"Unsupported profile '{prof}'.")


def _read_manifest_text_safe(path: Path, approved_roots: tuple[Path, ...]) -> str:
    fd, _ = _open_existing_regular_file_fd(path, approved_roots=approved_roots)
    try:
        raw = _read_fd_bounded(fd, 524_288)
    finally:
        os.close(fd)
    return raw.decode("utf-8", errors="replace")


def project_detect_handler(args: ProjectDetectInput, ctx: ToolExecutionContext) -> ProjectDetectOutput:
    root = _resolve_dir(args.path, ctx)
    stacks: list[str] = []
    manifests: list[str] = []
    meta: dict[str, Any] = {}
    project_name: str | None = None

    pkg_candidates = [root / "package.json", root / "apps" / "desktop" / "package.json"]
    for p in pkg_candidates:
        if p.exists() and p.is_file():
            manifests.append(str(p.relative_to(root)).replace("\\", "/"))
            if "node" not in stacks:
                stacks.append("node")
            try:
                parsed = json.loads(_read_manifest_text_safe(p, ctx.approved_roots))
                project_name = project_name or parsed.get("name")
                meta["node_scripts"] = list((parsed.get("scripts") or {}).keys())[:15]
            except Exception:  # noqa: BLE001
                pass

    py_candidates = [root / "pyproject.toml", root / "apps" / "intelligence" / "pyproject.toml"]
    for p in py_candidates:
        if p.exists() and p.is_file():
            manifests.append(str(p.relative_to(root)).replace("\\", "/"))
            if "python" not in stacks:
                stacks.append("python")
            try:
                parsed = tomllib.loads(_read_manifest_text_safe(p, ctx.approved_roots))
                proj = parsed.get("project") or {}
                project_name = project_name or proj.get("name")
                if proj.get("requires-python"):
                    meta["requires_python"] = proj["requires-python"]
            except Exception:  # noqa: BLE001
                pass

    cargo_candidates = [root / "Cargo.toml", root / "apps" / "desktop" / "src-tauri" / "Cargo.toml"]
    for p in cargo_candidates:
        if p.exists() and p.is_file():
            manifests.append(str(p.relative_to(root)).replace("\\", "/"))
            if "rust" not in stacks:
                stacks.append("rust")
            try:
                parsed = tomllib.loads(_read_manifest_text_safe(p, ctx.approved_roots))
                pkg = parsed.get("package") or {}
                project_name = project_name or pkg.get("name")
            except Exception:  # noqa: BLE001
                pass

    if (root / "README.md").exists():
        manifests.append("README.md")

    return ProjectDetectOutput(
        root_path=str(root),
        project_name=project_name or root.name,
        stacks=stacks,
        manifests=manifests,
        has_readme=(root / "README.md").exists(),
        has_git=(root / ".git").exists(),
        metadata=meta,
    )


def _terminate_process_tree(proc: subprocess.Popen[bytes]) -> None:
    """Force-terminate child process and all descendants on timeout or cancellation."""
    if sys.platform == "win32":
        try:
            from nova.tools.system_tools import _get_windows_trusted_dirs, _verify_trusted_binary

            sys32 = _get_windows_trusted_dirs().get("system32")
            if sys32 is not None:
                taskkill_exe = _verify_trusted_binary(sys32 / "taskkill.exe", sys32)
                subprocess.run(
                    [str(taskkill_exe), "/F", "/T", "/PID", str(proc.pid)],
                    shell=False,
                    capture_output=True,
                    timeout=5.0,
                    check=False,
                )
        except Exception:  # noqa: BLE001
            pass
    try:
        if proc.poll() is None:
            proc.kill()
    except OSError:
        pass
    try:
        proc.wait(timeout=2.0)
    except Exception:  # noqa: BLE001
        pass


def project_run_tests_handler(args: ProjectRunTestsInput, ctx: ToolExecutionContext) -> ProjectRunTestsOutput:
    plan = resolve_project_test_execution(args.path, args.profile, ctx.approved_roots)

    if ctx.approved_execution_plan is not None:
        exp_exe = ctx.approved_execution_plan.get("executable")
        exp_dir = ctx.approved_execution_plan.get("project_dir")
        exp_cmd = ctx.approved_execution_plan.get("command")
        if (
            (exp_exe and _norm_case_path(plan.executable) != _norm_case_path(Path(str(exp_exe))))
            or (exp_dir and _norm_case_path(plan.workdir) != _norm_case_path(Path(str(exp_dir))))
            or (exp_cmd and " ".join(plan.argv) != str(exp_cmd))
        ):
            raise WorkspaceBoundaryError(
                "Resolved test executable or directory changed after user approval; refusing execution."
            )

    env = _sanitize_test_env(plan.workdir, ctx.approved_roots)
    creationflags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) if sys.platform == "win32" else 0

    proc = subprocess.Popen(
        list(plan.argv),
        cwd=str(plan.workdir),
        env=env,
        shell=False,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        creationflags=creationflags,
    )

    out_chunks: list[bytes] = []
    err_chunks: list[bytes] = []
    max_raw = 32_768

    def _drain_stream(stream: Any, bucket: list[bytes]) -> None:
        captured = 0
        try:
            while True:
                chunk = stream.read(4096)
                if not chunk:
                    break
                if captured < max_raw:
                    keep = chunk[: max_raw - captured]
                    bucket.append(keep)
                    captured += len(keep)
        finally:
            try:
                stream.close()
            except OSError:
                pass

    import threading

    t_out = threading.Thread(target=_drain_stream, args=(proc.stdout, out_chunks), daemon=True)
    t_err = threading.Thread(target=_drain_stream, args=(proc.stderr, err_chunks), daemon=True)
    t_out.start()
    t_err.start()

    timeout_sec = float(_RUN_TESTS_TIMEOUT_SEC)
    deadline = time.monotonic() + timeout_sec
    try:
        while proc.poll() is None:
            if ctx.cancel_token.cancelled:
                _terminate_process_tree(proc)
                raise RuntimeError("Test execution cancelled before completion.")
            if time.monotonic() >= deadline:
                _terminate_process_tree(proc)
                raise ToolTimeoutError(f"Test execution ({plan.profile}) exceeded {timeout_sec:.0f}s timeout.")
            time.sleep(0.05)
    finally:
        if proc.poll() is None:
            _terminate_process_tree(proc)
        t_out.join(timeout=1.5)
        t_err.join(timeout=1.5)

    stdout_txt = b"".join(out_chunks).decode("utf-8", errors="replace")
    stderr_txt = b"".join(err_chunks).decode("utf-8", errors="replace")
    combined = (stdout_txt + "\n" + stderr_txt).strip()[:16_000]
    return ProjectRunTestsOutput(
        workdir=str(plan.workdir),
        profile=plan.profile,
        executable=str(plan.executable),
        command=" ".join(plan.argv),
        exit_code=int(proc.returncode or 0),
        passed=proc.returncode == 0,
        output=fence_untrusted_content(f"project.run_tests:{plan.profile}", combined),
    )


def build_project_tools() -> list[ToolDefinition]:
    return [
        ToolDefinition(
            name="project.detect",
            description="Detect project stack (Python, Node, Rust), manifests, README, and Git metadata inside an approved folder.",
            input_model=ProjectDetectInput,
            output_model=ProjectDetectOutput,
            permission_category="read_only",
            risk_level="low",
            handler=project_detect_handler,
            timeout_sec=10.0,
            idempotent=True,
            reversible=True,
            target_extractor=lambda a: a.path,
        ),
        ToolDefinition(
            name="project.run_tests",
            description="Run an allowlisted project test profile (pytest, vitest, cargo_test) inside an approved directory (requires approval).",
            input_model=ProjectRunTestsInput,
            output_model=ProjectRunTestsOutput,
            permission_category="execution",
            risk_level="high",
            handler=project_run_tests_handler,
            timeout_sec=50.0,
            idempotent=True,
            reversible=True,
            target_extractor=lambda a: f"{a.profile} in {a.path}",
            requires_explicit_approval=True,
        ),
    ]
