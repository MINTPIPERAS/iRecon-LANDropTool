from __future__ import annotations

from pathlib import Path

import pytest

from irecon import workspace
from irecon.transfer.intake import import_file, import_tree


@pytest.fixture()
def usb_root(tmp_path: Path) -> Path:
    root = tmp_path / "usb"
    root.mkdir()
    return root


@pytest.fixture()
def target_root(tmp_path: Path, monkeypatch) -> Path:
    root = tmp_path / "workspace" / "pulseq"
    root.mkdir(parents=True)
    monkeypatch.setattr(workspace, "WORKSPACE_ROOT", root)
    return root


def test_import_file_copies_into_the_fixed_workspace(
    usb_root: Path, target_root: Path
) -> None:
    source = usb_root / "payload.bin"
    source.write_bytes(b"hello")
    progress: list[tuple[int, int]] = []

    result = import_file(
        source_path=source,
        source_root=usb_root,
        progress=lambda sent, total: progress.append((sent, total)),
    )

    assert (target_root / "payload.bin").read_bytes() == b"hello"
    assert not (target_root / "payload.bin.irecon.part").exists()
    assert result.target_path == str(target_root / "payload.bin")
    assert progress[-1] == (5, 5)


def test_import_file_refuses_to_overwrite_without_flag(
    usb_root: Path, target_root: Path
) -> None:
    source = usb_root / "payload.bin"
    source.write_bytes(b"new")
    (target_root / "payload.bin").write_bytes(b"old")

    with pytest.raises(Exception) as error:
        import_file(source_path=source, source_root=usb_root)

    assert "同名文件" in str(error.value)
    assert (target_root / "payload.bin").read_bytes() == b"old"


def test_import_file_resumes_from_partial(usb_root: Path, target_root: Path) -> None:
    source = usb_root / "payload.bin"
    source.write_bytes(b"hello")
    (target_root / "payload.bin.irecon.part").write_bytes(b"he")

    result = import_file(source_path=source, source_root=usb_root)

    assert (target_root / "payload.bin").read_bytes() == b"hello"
    assert result.resumed_from == 2


def test_import_tree_keeps_structure_and_empty_directories(
    usb_root: Path, target_root: Path
) -> None:
    folder = usb_root / "case-01"
    (folder / "nested").mkdir(parents=True)
    (folder / "empty").mkdir()
    (folder / "root.txt").write_text("root", encoding="utf-8")
    (folder / "nested" / "child.txt").write_text("child", encoding="utf-8")

    result = import_tree(source_path=folder, source_root=usb_root)

    assert (target_root / "case-01" / "root.txt").read_text(encoding="utf-8") == "root"
    assert (
        target_root / "case-01" / "nested" / "child.txt"
    ).read_text(encoding="utf-8") == "child"
    assert (target_root / "case-01" / "empty").is_dir()
    assert result.ok_count == 2
    assert result.remote_root == str(target_root / "case-01")


def test_import_tree_uses_the_source_folder_name_by_default(
    usb_root: Path, target_root: Path
) -> None:
    folder = usb_root / "序列数据"
    folder.mkdir()
    (folder / "a.txt").write_text("a", encoding="utf-8")

    import_tree(source_path=folder, source_root=usb_root)

    assert (target_root / "序列数据" / "a.txt").is_file()


def test_import_rejects_sources_outside_the_selected_drive(
    usb_root: Path, target_root: Path, tmp_path: Path
) -> None:
    outside = tmp_path / "outside.bin"
    outside.write_bytes(b"x")

    with pytest.raises(ValueError, match="来源必须是所选 U 盘"):
        import_file(source_path=outside, source_root=usb_root)


def test_import_rejects_the_drive_root_itself(usb_root: Path, target_root: Path) -> None:
    with pytest.raises(ValueError, match="不能直接导入 U 盘根目录"):
        import_tree(source_path=usb_root, source_root=usb_root)


def test_import_requires_an_existing_workspace(
    usb_root: Path, tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(workspace, "WORKSPACE_ROOT", tmp_path / "missing")
    source = usb_root / "payload.bin"
    source.write_bytes(b"x")

    with pytest.raises(ValueError, match="目标目录不存在"):
        import_file(source_path=source, source_root=usb_root)


def test_import_rejects_workspace_inside_the_source_drive(
    usb_root: Path, monkeypatch
) -> None:
    nested = usb_root / "local"
    nested.mkdir()
    monkeypatch.setattr(workspace, "WORKSPACE_ROOT", nested)
    source = usb_root / "payload.bin"
    source.write_bytes(b"x")

    with pytest.raises(ValueError, match="目标目录不能位于来源 U 盘内"):
        import_file(source_path=source, source_root=usb_root)


def test_import_ignores_fat32_limits_for_the_local_destination(
    usb_root: Path, target_root: Path
) -> None:
    # The FAT32 cap only applies to writes to a FAT32 USB drive; the local
    # destination is not checked even though the source sits on the removable
    # drive. A tiny file is enough to prove the import path does not raise.
    source = usb_root / "payload.bin"
    source.write_bytes(b"content")

    result = import_file(source_path=source, source_root=usb_root)

    assert result.size == 7
