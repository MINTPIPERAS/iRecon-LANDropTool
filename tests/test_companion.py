from __future__ import annotations

from pathlib import Path

from irecon.companion import resolve_companion_source


def make_roots(tmp_path: Path) -> tuple[Path, Path]:
    a_root = tmp_path / "a"
    b_root = tmp_path / "b"
    a_root.mkdir()
    b_root.mkdir()
    return a_root, b_root


def test_folder_maps_to_same_relative_path(tmp_path: Path) -> None:
    a_root, b_root = make_roots(tmp_path)
    (a_root / "case").mkdir()
    (b_root / "case").mkdir()
    (b_root / "case" / "image.dcm").write_bytes(b"")

    source = resolve_companion_source(
        a_root / "case",
        recursive=True,
        a_root=str(a_root),
        b_root=str(b_root),
        a_remote_name="2026-12-09_case",
    )

    assert source is not None
    assert source.b_path == b_root / "case"
    assert source.kind == "folder"
    assert source.remote_parent == "inside_a"
    assert source.info_name == "2026-12-09_case_info.json"
    assert source.a_relative == "case"
    assert source.b_relative == "case"


def test_a_root_itself_maps_to_b_root(tmp_path: Path) -> None:
    a_root, b_root = make_roots(tmp_path)
    (b_root / "image.dcm").write_bytes(b"")

    source = resolve_companion_source(
        a_root,
        recursive=True,
        a_root=str(a_root),
        b_root=str(b_root),
        a_remote_name="case",
    )

    assert source is not None
    assert source.b_path == b_root
    assert source.a_relative == "."
    assert source.b_relative == "."
    assert source.info_name == "case_info.json"


def test_file_maps_to_same_named_dcm(tmp_path: Path) -> None:
    a_root, b_root = make_roots(tmp_path)
    (a_root / "case").mkdir()
    (b_root / "case").mkdir()
    (a_root / "case" / "img.dcm").write_bytes(b"a")
    (b_root / "case" / "img.dcm").write_bytes(b"b")

    source = resolve_companion_source(
        a_root / "case" / "img.dcm",
        recursive=False,
        a_root=str(a_root),
        b_root=str(b_root),
        a_remote_name=None,
    )

    assert source is not None
    assert source.b_path == b_root / "case" / "img.dcm"
    assert source.kind == "file"
    assert source.remote_parent == "sibling"
    assert source.info_name == "img_info.json"


def test_missing_b_is_silently_skipped(tmp_path: Path) -> None:
    a_root, b_root = make_roots(tmp_path)
    (a_root / "case").mkdir()

    assert (
        resolve_companion_source(
            a_root / "case",
            recursive=True,
            a_root=str(a_root),
            b_root=str(b_root),
            a_remote_name="case",
        )
        is None
    )


def test_type_mismatch_is_skipped(tmp_path: Path) -> None:
    a_root, b_root = make_roots(tmp_path)
    (a_root / "case").mkdir()
    (b_root / "case").write_bytes(b"not a directory")

    assert (
        resolve_companion_source(
            a_root / "case",
            recursive=True,
            a_root=str(a_root),
            b_root=str(b_root),
            a_remote_name="case",
        )
        is None
    )


def test_file_must_be_dcm_on_b_side(tmp_path: Path) -> None:
    a_root, b_root = make_roots(tmp_path)
    (a_root / "case").mkdir()
    (b_root / "case").mkdir()
    (a_root / "case" / "img.dcm").write_bytes(b"a")
    (b_root / "case" / "img.dcm").write_bytes(b"b")
    (b_root / "case" / "img.txt").write_bytes(b"b")

    assert (
        resolve_companion_source(
            a_root / "case" / "img.txt",
            recursive=False,
            a_root=str(a_root),
            b_root=str(b_root),
            a_remote_name=None,
        )
        is None
    )


def test_outside_a_root_is_skipped(tmp_path: Path) -> None:
    a_root, b_root = make_roots(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()

    assert (
        resolve_companion_source(
            outside,
            recursive=True,
            a_root=str(a_root),
            b_root=str(b_root),
            a_remote_name="outside",
        )
        is None
    )


def test_unset_or_overlapping_roots_are_disabled(tmp_path: Path) -> None:
    a_root, b_root = make_roots(tmp_path)
    (a_root / "case").mkdir()

    assert (
        resolve_companion_source(
            a_root / "case",
            recursive=True,
            a_root="",
            b_root=str(b_root),
            a_remote_name="case",
        )
        is None
    )
    assert (
        resolve_companion_source(
            a_root / "case",
            recursive=True,
            a_root=str(a_root),
            b_root=str(a_root),
            a_remote_name="case",
        )
        is None
    )
    assert (
        resolve_companion_source(
            a_root / "case",
            recursive=True,
            a_root=str(a_root),
            b_root=str(a_root / "nested"),
            a_remote_name="case",
        )
        is None
    )
