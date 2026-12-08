from __future__ import annotations

from pathlib import Path

from irecon import workspace


def test_describe_workspace_reports_missing_directory(monkeypatch, tmp_path) -> None:
    root = tmp_path / "missing" / "pulseq"
    monkeypatch.setattr(workspace, "WORKSPACE_ROOT", root)

    info = workspace.describe_workspace()

    assert info["root"] == str(root)
    assert info["exists"] is False
    assert info["writable"] is False
    assert info["total"] >= 0
    assert info["free"] >= 0


def test_describe_workspace_reports_existing_directory(monkeypatch, tmp_path) -> None:
    root = tmp_path / "pulseq"
    root.mkdir()
    monkeypatch.setattr(workspace, "WORKSPACE_ROOT", root)

    info = workspace.describe_workspace()

    assert info == {
        "root": str(root),
        "exists": True,
        "writable": True,
        "total": info["total"],
        "free": info["free"],
    }
    assert info["total"] > 0


def test_is_inside_workspace_rejects_outside_and_root(monkeypatch, tmp_path) -> None:
    root = tmp_path / "pulseq"
    root.mkdir()
    nested = root / "case" / "file.txt"
    nested.parent.mkdir()
    nested.write_text("x", encoding="utf-8")
    outside = tmp_path / "elsewhere.txt"
    outside.write_text("x", encoding="utf-8")
    monkeypatch.setattr(workspace, "WORKSPACE_ROOT", root)

    assert workspace.is_inside_workspace(nested) is True
    assert workspace.is_inside_workspace(root) is True
    assert workspace.is_inside_workspace(root, allow_root=False) is False
    assert workspace.is_inside_workspace(outside) is False


def test_ensure_workspace_requires_a_directory(monkeypatch, tmp_path) -> None:
    root = tmp_path / "pulseq"
    monkeypatch.setattr(workspace, "WORKSPACE_ROOT", root)

    try:
        workspace.ensure_workspace()
    except ValueError as exc:
        assert "不存在" in str(exc)
    else:  # pragma: no cover - the assertion above is the expected path
        raise AssertionError("missing workspace should raise")

    root.mkdir()
    assert workspace.ensure_workspace() == root

    file_root = tmp_path / "not-a-dir"
    file_root.write_text("x", encoding="utf-8")
    monkeypatch.setattr(workspace, "WORKSPACE_ROOT", file_root)
    try:
        workspace.ensure_workspace()
    except ValueError as exc:
        assert "不是文件夹" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("file workspace should raise")


def test_default_workspace_path_is_the_required_location() -> None:
    assert Path(r"D:\NMS\NeuBin\appdata\sequence\pulseq") == workspace.WORKSPACE_ROOT
