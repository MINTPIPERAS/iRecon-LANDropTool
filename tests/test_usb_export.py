from __future__ import annotations

import collections
import threading
from pathlib import Path

import pytest

from irecon.transfer import export as export_module
from irecon.transfer.errors import TransferCancelled, TransferError
from irecon.transfer.export import (
    CHUNK_SIZE,
    FAT32_MAX_FILE_SIZE,
    export_file,
    export_tree,
)

Usage = collections.namedtuple("Usage", "total used free")


def make_source(tmp_path: Path, name: str, payload: bytes) -> Path:
    source_dir = tmp_path / "source"
    source_dir.mkdir(exist_ok=True)
    source = source_dir / name
    source.write_bytes(payload)
    return source


def make_target(tmp_path: Path) -> Path:
    target = tmp_path / "usb"
    target.mkdir()
    return target


def test_export_file_copies_content_and_reports_progress(tmp_path) -> None:
    source = make_source(tmp_path, "a.bin", b"hello")
    target = make_target(tmp_path)
    progress: list[tuple[int, int]] = []

    result = export_file(
        local_path=source,
        destination_root=target,
        progress=lambda sent, total: progress.append((sent, total)),
    )

    assert (target / "a.bin").read_bytes() == b"hello"
    assert (target / "a.bin").stat().st_mtime_ns == source.stat().st_mtime_ns
    assert not (target / "a.bin.irecon.part").exists()
    assert result.size == 5
    assert result.resumed_from == 0
    assert progress[-1] == (5, 5)


def test_export_file_refuses_existing_target_without_overwrite(tmp_path) -> None:
    source = make_source(tmp_path, "a.bin", b"new")
    target = make_target(tmp_path)
    (target / "a.bin").write_bytes(b"old")

    with pytest.raises(TransferError) as error:
        export_file(local_path=source, destination_root=target)

    assert error.value.code == "target_exists"
    assert (target / "a.bin").read_bytes() == b"old"


def test_export_file_overwrites_when_asked(tmp_path) -> None:
    source = make_source(tmp_path, "a.bin", b"new")
    target = make_target(tmp_path)
    (target / "a.bin").write_bytes(b"old")

    export_file(local_path=source, destination_root=target, overwrite=True)

    assert (target / "a.bin").read_bytes() == b"new"


def test_export_file_resumes_from_partial(tmp_path) -> None:
    source = make_source(tmp_path, "a.bin", b"hello")
    target = make_target(tmp_path)
    (target / "a.bin.irecon.part").write_bytes(b"he")

    result = export_file(local_path=source, destination_root=target)

    assert result.resumed_from == 2
    assert (target / "a.bin").read_bytes() == b"hello"
    assert not (target / "a.bin.irecon.part").exists()


def test_export_file_rejects_partial_larger_than_source(tmp_path) -> None:
    source = make_source(tmp_path, "a.bin", b"hello")
    target = make_target(tmp_path)
    (target / "a.bin.irecon.part").write_bytes(b"more-than-source")

    with pytest.raises(TransferError) as error:
        export_file(local_path=source, destination_root=target)

    assert error.value.code == "state_conflict"


def test_export_file_cancel_keeps_partial(tmp_path) -> None:
    source = make_source(tmp_path, "big.bin", b"x" * (CHUNK_SIZE + 10))
    target = make_target(tmp_path)
    cancel = threading.Event()

    def progress(sent: int, _total: int) -> None:
        if sent:
            cancel.set()

    with pytest.raises(TransferCancelled):
        export_file(
            local_path=source,
            destination_root=target,
            progress=progress,
            cancel=cancel,
        )

    assert (target / "big.bin.irecon.part").exists()
    assert not (target / "big.bin").exists()


def test_export_file_detects_source_change(tmp_path) -> None:
    source = make_source(tmp_path, "a.bin", b"hello")
    target = make_target(tmp_path)

    def progress(_sent: int, _total: int) -> None:
        source.write_bytes(b"changed-content")

    with pytest.raises(TransferError) as error:
        export_file(local_path=source, destination_root=target, progress=progress)

    assert error.value.code == "local_changed"
    assert not (target / "a.bin").exists()


def test_export_file_reports_insufficient_space(tmp_path, monkeypatch) -> None:
    source = make_source(tmp_path, "a.bin", b"hello")
    target = make_target(tmp_path)
    monkeypatch.setattr(
        export_module.shutil,
        "disk_usage",
        lambda _path: Usage(total=100, used=99, free=1),
    )

    with pytest.raises(TransferError) as error:
        export_file(local_path=source, destination_root=target)

    assert error.value.code == "insufficient_space"
    assert not (target / "a.bin.irecon.part").exists()


def test_export_file_rejects_large_file_on_fat32(tmp_path, monkeypatch) -> None:
    source = make_source(tmp_path, "a.bin", b"hello")
    target = make_target(tmp_path)
    monkeypatch.setattr(
        export_module,
        "_source_signature",
        lambda _path: (FAT32_MAX_FILE_SIZE + 1, 0),
    )

    with pytest.raises(TransferError) as error:
        export_file(
            local_path=source,
            destination_root=target,
            filesystem="FAT32",
        )

    assert error.value.code == "file_too_large"


def test_export_file_maps_disconnected_drive(tmp_path, monkeypatch) -> None:
    source = make_source(tmp_path, "a.bin", b"hello")
    target = make_target(tmp_path)

    def fail_fsync(_fd: int) -> None:
        raise OSError(22, "device gone")

    monkeypatch.setattr(export_module.os, "fsync", fail_fsync)
    # Windows OSError carries winerror, not the POSIX errno, in the real case.
    monkeypatch.setattr(
        export_module,
        "_is_removed",
        lambda exc: True,
    )

    with pytest.raises(TransferError) as error:
        export_file(local_path=source, destination_root=target)

    assert error.value.code == "usb_removed"
    assert (target / "a.bin.irecon.part").exists()


def test_export_file_rejects_same_source_and_target(tmp_path) -> None:
    target = make_target(tmp_path)
    source = target / "a.bin"
    source.write_bytes(b"hello")

    with pytest.raises(TransferError) as error:
        export_file(local_path=source, destination_root=target)

    assert error.value.code == "same_file"


def test_export_tree_preserves_structure_and_empty_dirs(tmp_path) -> None:
    source = tmp_path / "project"
    (source / "sub").mkdir(parents=True)
    (source / "empty").mkdir()
    (source / "root.txt").write_bytes(b"root")
    (source / "sub" / "child.txt").write_bytes(b"child")
    target = make_target(tmp_path)

    result = export_tree(
        local_path=source,
        destination_root=target,
        remote_name="project-copy",
    )

    exported = target / "project-copy"
    assert (exported / "root.txt").read_bytes() == b"root"
    assert (exported / "sub" / "child.txt").read_bytes() == b"child"
    assert (exported / "empty").is_dir()
    assert result.ok_count == 2
    assert result.failed_count == 0
    assert result.size == 9


def test_export_tree_continues_after_target_conflict(tmp_path) -> None:
    source = tmp_path / "project"
    source.mkdir()
    (source / "a.txt").write_bytes(b"new-a")
    (source / "b.txt").write_bytes(b"new-b")
    target = make_target(tmp_path)
    existing = target / "project-copy"
    existing.mkdir()
    (existing / "a.txt").write_bytes(b"old-a")

    result = export_tree(
        local_path=source,
        destination_root=target,
        remote_name="project-copy",
    )

    assert result.ok_count == 1
    assert result.failed_count == 1
    assert result.files[0].error_code == "target_exists"
    assert (existing / "a.txt").read_bytes() == b"old-a"
    assert (existing / "b.txt").read_bytes() == b"new-b"


def test_export_tree_aborts_when_drive_disappears(tmp_path, monkeypatch) -> None:
    source = tmp_path / "project"
    source.mkdir()
    (source / "a.txt").write_bytes(b"a")
    target = make_target(tmp_path)

    def broken_copy(*_args, **_kwargs):
        raise TransferError("U 盘已断开", code="usb_removed")

    monkeypatch.setattr(export_module, "copy_one", broken_copy)

    with pytest.raises(TransferError) as error:
        export_tree(
            local_path=source,
            destination_root=target,
            remote_name="project-copy",
        )

    assert error.value.code == "usb_removed"


def test_export_tree_prechecks_space_before_creating_target(tmp_path, monkeypatch) -> None:
    source = tmp_path / "project"
    source.mkdir()
    (source / "a.txt").write_bytes(b"hello")
    target = make_target(tmp_path)
    monkeypatch.setattr(
        export_module.shutil,
        "disk_usage",
        lambda _path: Usage(total=100, used=99, free=1),
    )

    with pytest.raises(TransferError) as error:
        export_tree(
            local_path=source,
            destination_root=target,
            remote_name="project-copy",
        )

    assert error.value.code == "insufficient_space"
    assert not (target / "project-copy").exists()
