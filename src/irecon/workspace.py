"""The single local directory this build is allowed to import into or clean.

Both the USB import direction and the local-file deletion feature are confined
to :data:`WORKSPACE_ROOT`. Keeping the path in one module means the API, the
copy engine and the tests cannot drift apart, and it keeps the frontend from
being able to choose an arbitrary destination.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Any

WORKSPACE_ROOT = Path(r"D:\NMS\NeuBin\appdata\sequence\pulseq")


def workspace_root() -> Path:
    """Return the configured workspace path (tests monkeypatch the constant)."""
    return WORKSPACE_ROOT


def _resolved(path: str | Path) -> Path:
    return Path(path).expanduser().resolve()


def is_inside_workspace(path: str | Path, *, allow_root: bool = True) -> bool:
    """Whether ``path`` resolves to the workspace or one of its descendants."""
    root = _resolved(workspace_root())
    target = _resolved(path)
    if target == root:
        return allow_root
    return target.is_relative_to(root)


def ensure_workspace() -> Path:
    """Validate the workspace exists and is a directory.

    The directory is intentionally never created here: a missing path usually
    means the machine is not provisioned yet, and creating a tree on the wrong
    drive would hide that mistake.
    """
    root = workspace_root()
    if not root.exists():
        raise ValueError(f"目标目录不存在：{root}")
    if not root.is_dir():
        raise ValueError(f"目标路径不是文件夹：{root}")
    return root


def _disk_usage(path: Path) -> tuple[int, int]:
    """Return (total, free) from the nearest existing ancestor."""
    candidate = path
    while not candidate.exists() and candidate != candidate.parent:
        candidate = candidate.parent
    try:
        usage = shutil.disk_usage(candidate)
    except OSError:
        return 0, 0
    return int(usage.total), int(usage.free)


def describe_workspace() -> dict[str, Any]:
    """Snapshot for the UI: fixed root, availability and free space."""
    root = workspace_root()
    exists = root.is_dir()
    writable = exists and os.access(root, os.W_OK)
    total, free = _disk_usage(root)
    return {
        "root": str(root),
        "exists": exists,
        "writable": writable,
        "total": total,
        "free": free,
    }
