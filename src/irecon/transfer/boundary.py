"""Enforce that local transfer sources stay inside the configured root folder."""

from __future__ import annotations

from pathlib import Path
from typing import Union

PathLike = Union[str, Path]


def resolve_transfer_root(root: str) -> Path:
    """Validate the configured root's syntax without touching the filesystem."""
    text = root.strip()
    if not text:
        raise ValueError("传输根目录不能为空")
    path = Path(text).expanduser()
    if not path.is_absolute():
        raise ValueError("传输根目录必须是绝对路径")
    return path


def ensure_transfer_root(root: str) -> Path:
    """Return the resolved transfer root, requiring an existing directory."""
    path = resolve_transfer_root(root)
    try:
        resolved = path.resolve(strict=True)
    except OSError as exc:
        raise ValueError(f"传输根目录不存在或无法访问：{path}") from exc
    if not resolved.is_dir():
        raise ValueError(f"传输根目录不是文件夹：{path}")
    return resolved


def ensure_source_in_transfer_root(source: PathLike, root: str) -> Path:
    """Return the resolved source path, rejecting anything outside ``root``.

    Resolution follows symlinks/junctions on both sides so a path that looks
    contained textually cannot escape the configured boundary.
    """
    root_path = ensure_transfer_root(root)
    raw = Path(source).expanduser()
    try:
        resolved = raw.resolve(strict=True)
    except OSError as exc:
        raise ValueError(f"来源路径不存在或无法访问：{raw}") from exc
    if not resolved.is_relative_to(root_path):
        raise ValueError(f"来源路径必须位于传输根目录内：{root_path}")
    return resolved


def is_path_within_root(source: PathLike, root: str) -> bool:
    """Best-effort containment check that tolerates a not-yet-existing source."""
    root_path = resolve_transfer_root(root).resolve(strict=False)
    source_path = Path(source).expanduser().resolve(strict=False)
    return source_path.is_relative_to(root_path)
