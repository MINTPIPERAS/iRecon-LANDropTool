from __future__ import annotations

from pathlib import Path

import pytest

from irecon import deletion, workspace


@pytest.fixture()
def workspace_root(tmp_path: Path, monkeypatch) -> Path:
    root = tmp_path / "workspace" / "pulseq"
    root.mkdir(parents=True)
    monkeypatch.setattr(workspace, "WORKSPACE_ROOT", root)
    return root


def test_permanent_delete_removes_files_and_folders(workspace_root: Path) -> None:
    file_path = workspace_root / "old.bin"
    file_path.write_bytes(b"x")
    folder = workspace_root / "old-folder"
    (folder / "nested").mkdir(parents=True)
    (folder / "nested" / "child.txt").write_text("x", encoding="utf-8")

    result = deletion.delete_paths([file_path, folder], permanent=True)

    assert result.mode == "permanent"
    assert set(result.removed) == {str(file_path), str(folder)}
    assert result.failed == ()
    assert not file_path.exists()
    assert not folder.exists()


def test_delete_rejects_paths_outside_the_workspace(
    workspace_root: Path, tmp_path: Path
) -> None:
    outside = tmp_path / "outside.bin"
    outside.write_bytes(b"x")

    result = deletion.delete_paths([outside], permanent=True)

    assert result.removed == ()
    assert len(result.failed) == 1
    assert "只能操作指定目录内的文件" in result.failed[0]["error"]
    assert outside.exists()


def test_delete_rejects_the_workspace_root_itself(workspace_root: Path) -> None:
    result = deletion.delete_paths([workspace_root], permanent=True)

    assert result.removed == ()
    assert "只能操作指定目录内的文件" in result.failed[0]["error"]
    assert workspace_root.is_dir()


def test_delete_rejects_missing_paths_and_keeps_going(workspace_root: Path) -> None:
    missing = workspace_root / "missing.bin"
    present = workspace_root / "present.bin"
    present.write_bytes(b"x")

    result = deletion.delete_paths([missing, present], permanent=True)

    assert result.removed == (str(present),)
    assert len(result.failed) == 1
    assert result.failed[0]["path"] == str(missing)
    assert not present.exists()


def test_delete_deduplicates_selected_children(workspace_root: Path) -> None:
    folder = workspace_root / "folder"
    folder.mkdir()
    child = folder / "child.txt"
    child.write_text("x", encoding="utf-8")

    result = deletion.delete_paths([folder, child], permanent=True)

    assert result.removed == (str(folder),)
    assert result.failed == ()
    assert not folder.exists()


def test_recycle_mode_calls_the_shell(monkeypatch, workspace_root: Path) -> None:
    target = workspace_root / "recycle.bin"
    target.write_bytes(b"x")
    calls: list[Path] = []

    def fake_shell_delete(path: Path) -> None:
        calls.append(path)
        path.unlink()

    monkeypatch.setattr(deletion, "_shell_delete", fake_shell_delete)

    result = deletion.delete_paths([target], permanent=False)

    assert result.mode == "recycle"
    assert result.removed == (str(target),)
    assert calls == [target]
    assert not target.exists()


def test_recycle_failure_is_reported(monkeypatch, workspace_root: Path) -> None:
    target = workspace_root / "busy.bin"
    target.write_bytes(b"x")

    def failing_shell_delete(path: Path) -> None:
        raise OSError("文件正在被使用")

    monkeypatch.setattr(deletion, "_shell_delete", failing_shell_delete)

    result = deletion.delete_paths([target], permanent=False)

    assert result.removed == ()
    assert result.failed[0]["error"] == "文件正在被使用"
    assert target.exists()


def test_validate_delete_path_rejects_non_absolute_paths(
    workspace_root: Path,
) -> None:
    with pytest.raises(ValueError, match="绝对路径"):
        deletion.validate_delete_path("relative/file.txt")


def test_delete_paths_requires_at_least_one_path(workspace_root: Path) -> None:
    with pytest.raises(ValueError, match="请选择"):
        deletion.delete_paths([], permanent=True)
