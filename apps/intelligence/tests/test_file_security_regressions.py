"""Security regression tests for Remediation A: exclusive create, temp files, reparse guards, backups, and rename."""

from __future__ import annotations

import concurrent.futures
import os
import subprocess
import sys
from pathlib import Path

import pytest

from nova.models.provider import CancellationToken
from nova.security.policy import WorkspaceBoundaryError, normalize_approved_roots
from nova.tools import file_tools
from nova.tools.file_tools import (
    FileCreateInput,
    FileRenameInput,
    FileWriteInput,
    _atomic_write_text,
    file_create_handler,
    file_rename_handler,
    file_write_handler,
)
from nova.tools.registry import ToolExecutionContext


def _ctx(ws: Path, data_dir: Path, inv_id: str = "inv_sec_1") -> ToolExecutionContext:
    return ToolExecutionContext(
        task_id="task_sec_1",
        invocation_id=inv_id,
        approved_roots=normalize_approved_roots([str(ws)]),
        data_dir=data_dir,
        cancel_token=CancellationToken(),
    )


def _create_junction(link_path: Path, target_dir: Path) -> bool:
    if sys.platform != "win32":
        return False
    proc = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(link_path), str(target_dir)],
        capture_output=True,
        text=True,
        check=False,
    )
    return proc.returncode == 0


def test_file_create_cannot_overwrite_existing_or_lose_race(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    data = tmp_path / "data"
    ws.mkdir()
    data.mkdir()
    ctx = _ctx(ws, data)

    existing = ws / "existing.txt"
    existing.write_text("KEEP_ME", encoding="utf-8")

    with pytest.raises(FileExistsError):
        file_create_handler(FileCreateInput(path="existing.txt", content="OVERWRITE"), ctx)
    assert existing.read_text(encoding="utf-8") == "KEEP_ME"

    # Concurrent file.create race against exact same target: exactly 1 succeeds
    def _attempt(idx: int) -> str:
        res = file_create_handler(
            FileCreateInput(path="race.txt", content=f"winner_{idx}"),
            _ctx(ws, data, f"inv_race_{idx}"),
        )
        return res.path

    winners: list[str] = []
    conflicts = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        futs = [pool.submit(_attempt, i) for i in range(12)]
        for f in futs:
            try:
                winners.append(f.result())
            except FileExistsError:
                conflicts += 1

    assert len(winners) == 1
    assert conflicts == 11
    race_text = (ws / "race.txt").read_text(encoding="utf-8")
    assert race_text.startswith("winner_")


def test_temp_file_collision_and_symlink_protection(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ws = tmp_path / "ws"
    outside = tmp_path / "outside"
    data = tmp_path / "data"
    ws.mkdir()
    outside.mkdir()
    data.mkdir()
    roots = normalize_approved_roots([str(ws)])
    ctx = _ctx(ws, data)

    # Pre-existing decoy temp file matching first candidate must remain untouched while second candidate succeeds
    decoy = ws / ".nova_tmp_colliding_decoy.tmp"
    decoy.write_text("DECOY_INTACT", encoding="utf-8")
    outside_secret = outside / "victim.txt"
    outside_secret.write_text("OUTSIDE_INTACT", encoding="utf-8")

    seq = iter([".nova_tmp_colliding_decoy.tmp", ".nova_tmp_fresh_unpredictable_999.tmp"])
    monkeypatch.setattr(file_tools, "_generate_temp_filename", lambda: next(seq))

    target = ws / "safe.txt"
    written, _sha = _atomic_write_text(target, "new body", approved_roots=roots)
    assert written == b"new body"
    assert decoy.read_text(encoding="utf-8") == "DECOY_INTACT"
    assert not (ws / ".nova_tmp_fresh_unpredictable_999.tmp").exists()

    # If symlink/file exists at EVERY generated temp path candidate, fail cleanly without touching symlink target
    sym_tmp = ws / ".nova_tmp_sym_trap.tmp"
    try:
        os.symlink(outside_secret, sym_tmp)
        colliding_name = ".nova_tmp_sym_trap.tmp"
    except OSError:
        # Unprivileged Windows may require Developer Mode for file symlinks; decoy file tests exclusive O_EXCL too
        colliding_name = ".nova_tmp_colliding_decoy.tmp"

    monkeypatch.setattr(file_tools, "_generate_temp_filename", lambda: colliding_name)
    with pytest.raises(FileExistsError):
        file_write_handler(FileWriteInput(path="safe.txt", content="should_not_land"), ctx)

    assert outside_secret.read_text(encoding="utf-8") == "OUTSIDE_INTACT"
    assert decoy.read_text(encoding="utf-8") == "DECOY_INTACT"
    assert target.read_text(encoding="utf-8") == "new body"


def test_failed_writes_leave_zero_orphaned_temp_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ws = tmp_path / "ws"
    data = tmp_path / "data"
    ws.mkdir()
    data.mkdir()
    roots = normalize_approved_roots([str(ws)])

    target = ws / "target.txt"
    target.write_text("initial", encoding="utf-8")
    unrelated_tmp = ws / ".nova_tmp_preexisting.tmp"
    unrelated_tmp.write_text("user decoy", encoding="utf-8")

    def _boom(_fd: int, _data: bytes) -> None:
        raise OSError("simulated disk write failure")

    monkeypatch.setattr(file_tools, "_write_all_fd", _boom)
    with pytest.raises(OSError, match="simulated disk write failure"):
        _atomic_write_text(target, "broken write", approved_roots=roots)

    assert target.read_text(encoding="utf-8") == "initial"
    assert unrelated_tmp.exists()
    remaining_tmps = [p.name for p in ws.iterdir() if p.name.startswith(".nova_tmp_")]
    assert remaining_tmps == [".nova_tmp_preexisting.tmp"]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows NTFS junction test")
def test_windows_junction_parent_redirection_and_backup_link_blocked(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    outside = tmp_path / "outside"
    data = tmp_path / "data"
    ws.mkdir()
    outside.mkdir()
    data.mkdir()
    (outside / "secret.txt").write_text("TOP_SECRET", encoding="utf-8")

    junc = ws / "linked_sub"
    if not _create_junction(junc, outside):
        pytest.skip("Unable to create NTFS junction in test directory")

    ctx = _ctx(ws, data)
    with pytest.raises(WorkspaceBoundaryError):
        file_create_handler(FileCreateInput(path=r"linked_sub\new.txt", content="x"), ctx)
    with pytest.raises(WorkspaceBoundaryError):
        file_write_handler(FileWriteInput(path=r"linked_sub\secret.txt", content="x"), ctx)
    with pytest.raises(WorkspaceBoundaryError):
        file_rename_handler(FileRenameInput(source_path=r"linked_sub\secret.txt", destination_path="stolen.txt"), ctx)
    assert (outside / "secret.txt").read_text(encoding="utf-8") == "TOP_SECRET"

    # Parent directory handle check rejects reparse dir even if bypassed around resolve_safe_workspace_path
    with pytest.raises(WorkspaceBoundaryError):
        file_tools.verify_directory_no_reparse(junc, ctx.approved_roots)

    # Recovery backup path with junction or colliding .bak fails closed
    (ws / "good.txt").write_text("v1", encoding="utf-8")
    rec_root = data / "recovery"
    rec_root.mkdir(parents=True, exist_ok=True)
    rec_task = rec_root / ctx.task_id
    if _create_junction(rec_task, outside):
        with pytest.raises(WorkspaceBoundaryError):
            file_write_handler(FileWriteInput(path="good.txt", content="v2"), ctx)
        assert (ws / "good.txt").read_text(encoding="utf-8") == "v1"

    # Pre-existing .bak collision inside recovery folder fails closed without overwriting decoy backup
    data_clean = tmp_path / "data_clean"
    rec_clean = data_clean / "recovery" / ctx.task_id
    rec_clean.mkdir(parents=True, exist_ok=True)
    colliding_bak = rec_clean / f"{ctx.invocation_id}_good.txt.bak"
    colliding_bak.write_text("DO_NOT_OVERWRITE_BAK", encoding="utf-8")
    with pytest.raises(FileExistsError):
        file_write_handler(FileWriteInput(path="good.txt", content="v2"), _ctx(ws, data_clean, ctx.invocation_id))
    assert colliding_bak.read_text(encoding="utf-8") == "DO_NOT_OVERWRITE_BAK"
    assert (ws / "good.txt").read_text(encoding="utf-8") == "v1"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows parent junction swap race simulation")
def test_mid_write_parent_directory_junction_swap_fails_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ws = tmp_path / "ws"
    outside = tmp_path / "outside"
    data = tmp_path / "data"
    sub = ws / "sub"
    ws.mkdir()
    outside.mkdir()
    data.mkdir()
    sub.mkdir()
    outside_target = outside / "victim.txt"
    outside_target.write_text("OUTSIDE_UNTOUCHED", encoding="utf-8")
    roots = normalize_approved_roots([str(ws)])

    swapped = False
    target = sub / "victim.txt"
    orig_os_close = os.close

    def _swap_after_close(fd: int) -> None:
        orig_os_close(fd)
        nonlocal swapped
        if not swapped and sub.exists():
            swapped = True
            for p in list(sub.iterdir()):
                p.unlink(missing_ok=True)
            sub.rmdir()
            assert _create_junction(sub, outside)

    monkeypatch.setattr(os, "close", _swap_after_close)
    with pytest.raises(WorkspaceBoundaryError):
        _atomic_write_text(target, "HIJACKED", approved_roots=roots)
    assert outside_target.read_text(encoding="utf-8") == "OUTSIDE_UNTOUCHED"


def test_file_write_backup_and_non_overwriting_rename(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    data = tmp_path / "data"
    ws.mkdir()
    data.mkdir()
    ctx = _ctx(ws, data, "inv_backup_1")

    c_out = file_create_handler(FileCreateInput(path="sub/doc.txt", content="alpha"), ctx)
    assert c_out.verified is True
    assert c_out.previous_sha256 is None

    w_out = file_write_handler(FileWriteInput(path="sub/doc.txt", content="beta"), ctx)
    assert w_out.verified is True
    assert w_out.previous_sha256 == c_out.new_sha256
    assert w_out.backup_path is not None
    assert Path(w_out.backup_path).read_text(encoding="utf-8") == "alpha"

    # Pre-existing destination rejects file.rename atomically without overwriting dst
    (ws / "sub" / "already.txt").write_text("PROTECTED", encoding="utf-8")
    with pytest.raises(FileExistsError):
        file_rename_handler(FileRenameInput(source_path="sub/doc.txt", destination_path="sub/already.txt"), ctx)
    assert (ws / "sub" / "already.txt").read_text(encoding="utf-8") == "PROTECTED"
    assert (ws / "sub" / "doc.txt").read_text(encoding="utf-8") == "beta"

    r_out = file_rename_handler(FileRenameInput(source_path="sub/doc.txt", destination_path="sub/final.txt"), ctx)
    assert r_out.verified is True
    assert (ws / "sub" / "final.txt").read_text(encoding="utf-8") == "beta"
