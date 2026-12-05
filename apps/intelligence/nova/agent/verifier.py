"""Post-execution verification against actual tool outputs and filesystem receipts."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from nova.security.policy import WorkspaceBoundaryError, resolve_safe_workspace_path
from nova.tools.file_tools import hash_regular_file_sha256


@dataclass(frozen=True)
class ExecutedToolReceipt:
    invocation_id: str
    tool_name: str
    status: str
    output_data: dict[str, Any] = field(default_factory=dict)
    permission_decision: str = "allow"
    error_code: str | None = None


@dataclass
class VerificationResult:
    status: str  # "verified" | "partial" | "failed"
    summary: str
    checks_passed: list[str] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)


def verify_task_execution(
    *,
    objective: str,
    final_text: str,
    receipts: list[ExecutedToolReceipt],
    approved_roots: tuple[Path, ...],
) -> VerificationResult:
    """Verify final model claim against actual recorded tool executions and disk state."""
    checks: list[str] = []
    issues: list[str] = []

    if not final_text.strip():
        issues.append("Model produced an empty final summary.")

    completed = [r for r in receipts if r.status == "completed"]
    denied = [r for r in receipts if r.status == "denied"]
    failed = [r for r in receipts if r.status == "failed"]

    # Re-verify completed file modifications on disk when approved_roots exist
    for r in completed:
        if r.tool_name in ("file.create", "file.write"):
            target = str(r.output_data.get("path") or "")
            expected_sha = r.output_data.get("new_sha256")
            if not target or not approved_roots:
                checks.append(f"{r.tool_name}: recorded verified write receipt")
                continue
            try:
                resolved = resolve_safe_workspace_path(
                    target, approved_roots, allow_nonexistent_leaf=False, allow_root_directory=False
                )
                actual_sha = hash_regular_file_sha256(resolved, approved_roots=approved_roots)
                if expected_sha and actual_sha != expected_sha:
                    issues.append(f"Post-write verification mismatch for '{resolved.name}'.")
                else:
                    checks.append(f"{r.tool_name}: verified '{resolved.name}' on disk ({actual_sha[:10]})")
            except (WorkspaceBoundaryError, OSError) as exc:
                issues.append(f"Failed disk verification for '{target}': {exc}")
        elif r.tool_name == "file.rename":
            dst = str(r.output_data.get("destination_path") or "")
            try:
                resolved_dst = resolve_safe_workspace_path(
                    dst, approved_roots, allow_nonexistent_leaf=False, allow_root_directory=False
                )
                if resolved_dst.exists():
                    checks.append(f"file.rename: verified '{resolved_dst.name}' exists at destination")
                else:
                    issues.append(f"Renamed destination '{dst}' not found on disk.")
            except (WorkspaceBoundaryError, OSError) as exc:
                issues.append(f"Failed rename verification for '{dst}': {exc}")
        elif r.tool_name == "project.run_tests":
            passed = bool(r.output_data.get("passed"))
            profile = r.output_data.get("profile", "tests")
            if passed:
                checks.append(f"project.run_tests ({profile}): passed cleanly")
            else:
                issues.append(f"project.run_tests ({profile}) reported non-zero exit code.")
        else:
            checks.append(f"{r.tool_name}: completed")

    # Guard against fabricated success when user asked for repository/system action with 0 completed tools
    action_hints = ("readme", "file", "workspace", "git", "folder", "directory", "test", "cpu", "ram", "process")
    likely_needed_tools = any(w in objective.lower() for w in action_hints)
    if likely_needed_tools and len(completed) == 0:
        if denied:
            issues.append("Requested workspace/system operations were denied by permission policy.")
        elif failed:
            issues.append("All attempted tool calls failed; outcome cannot be verified.")
        else:
            issues.append("Objective referenced workspace/system data but zero tools were executed.")

    if issues:
        has_integrity_failure = any(
            "mismatch" in i or "Failed disk verification" in i or "not found on disk" in i
            for i in issues
        )
        status = (
            "partial"
            if (completed and final_text.strip() and not has_integrity_failure and not any("denied" in i for i in issues))
            else "failed"
        )
        if completed and denied and final_text.strip() and not has_integrity_failure:
            status = "partial"
        summary = "Verification issues: " + "; ".join(issues)
        if checks:
            summary += " | Passed: " + "; ".join(checks)
        return VerificationResult(status=status, summary=summary, checks_passed=checks, issues=issues)

    summary = (
        "Verified " + ", ".join(checks)
        if checks
        else "Response verified (no tool side effects performed)."
    )
    return VerificationResult(status="verified", summary=summary, checks_passed=checks, issues=[])
