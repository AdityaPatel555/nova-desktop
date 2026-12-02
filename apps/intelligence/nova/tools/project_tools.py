"""Project metadata detection and strictly allowlisted test runner tools."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from nova.security.policy import (
    ALLOWED_TEST_PROFILES,
    WorkspaceBoundaryError,
    fence_untrusted_content,
    resolve_safe_workspace_path,
)
from nova.tools.registry import ToolDefinition, ToolExecutionContext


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
    exit_code: int
    passed: bool
    output: str


def _resolve_dir(raw_path: str, ctx: ToolExecutionContext) -> Path:
    resolved = resolve_safe_workspace_path(raw_path, ctx.approved_roots, allow_nonexistent_leaf=False)
    if not resolved.is_dir():
        return resolved.parent
    return resolved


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
                parsed = json.loads(p.read_text(encoding="utf-8", errors="replace"))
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
                parsed = tomllib.loads(p.read_text(encoding="utf-8", errors="replace"))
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
                parsed = tomllib.loads(p.read_text(encoding="utf-8", errors="replace"))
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


def project_run_tests_handler(args: ProjectRunTestsInput, ctx: ToolExecutionContext) -> ProjectRunTestsOutput:
    workdir = _resolve_dir(args.path, ctx)
    profile = args.profile.strip().lower()
    if profile not in ALLOWED_TEST_PROFILES:
        raise WorkspaceBoundaryError(f"Test profile '{profile}' is not allowlisted.")

    if profile == "pytest":
        local_pytest = workdir / ".venv" / "Scripts" / "pytest.exe"
        cmd = [str(local_pytest if local_pytest.exists() else sys.executable)]
        if not local_pytest.exists():
            cmd.extend(["-m", "pytest"])
        cmd.append("-q")
    elif profile == "vitest":
        pnpm_bin = shutil.which("pnpm") or "pnpm"
        cmd = [pnpm_bin, "test"]
    elif profile == "cargo_test":
        cargo_bin = shutil.which("cargo")
        if cargo_bin is None:
            fallback = Path.home() / ".cargo" / "bin" / ("cargo.exe" if sys.platform == "win32" else "cargo")
            cargo_bin = str(fallback) if fallback.exists() else "cargo"
        cmd = [cargo_bin, "test"]
    else:
        raise WorkspaceBoundaryError(f"Unsupported profile '{profile}'.")

    # Pass sanitized minimal environment without arbitrary sensitive host variables.
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper() in {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "USERPROFILE", "HOME", "PATHEXT"}
    }
    proc = subprocess.run(
        cmd,
        cwd=str(workdir),
        env=env,
        shell=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=45.0,
        check=False,
    )
    combined = (proc.stdout + "\n" + proc.stderr).strip()[:16_000]
    return ProjectRunTestsOutput(
        workdir=str(workdir),
        profile=profile,
        exit_code=proc.returncode,
        passed=proc.returncode == 0,
        output=fence_untrusted_content(f"project.run_tests:{profile}", combined),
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
