"""Import files from a removable drive into the fixed local workspace.

The copy engine lives in :mod:`irecon.transfer.export`; this module only adds
the direction-specific boundaries: the source must sit inside the selected
removable drive and the destination is always :func:`workspace.workspace_root`.
"""

from __future__ import annotations

import threading
from pathlib import Path

from irecon import workspace
from irecon.transfer.export import (
    LOCAL_IMPORT,
    ExportResult,
    TreeResult,
    copy_one,
    export_tree,
)
from irecon.transfer.naming import validate_remote_name
from irecon.transfer.resume import CancelCheck, ProgressCallback
from irecon.transfer.scan import DEFAULT_MAX_FILES
from irecon.transfer.tree import FileProgress


def ensure_source_in_drive(source_path: str | Path, drive_root: str | Path) -> Path:
    """Resolve ``source_path`` and prove it belongs to the removable drive."""
    root = Path(drive_root).expanduser().resolve()
    source = Path(source_path).expanduser().resolve()
    if not root.is_dir():
        raise ValueError("所选 U 盘未连接，请重新插入后选择")
    if source == root:
        raise ValueError("不能直接导入 U 盘根目录，请选择其中的文件或文件夹")
    if not source.is_relative_to(root):
        raise ValueError("来源必须是所选 U 盘中的文件或文件夹")
    return source


def ensure_workspace_ready(drive_root: str | Path | None = None) -> Path:
    """Validate the fixed destination directory and that it is not the USB."""
    root = workspace.workspace_root()
    workspace.ensure_workspace()
    if drive_root is not None:
        drive = Path(drive_root).expanduser().resolve()
        target = root.resolve()
        if target == drive or target.is_relative_to(drive):
            raise ValueError("目标目录不能位于来源 U 盘内")
    return root


def default_folder_name(source: str | Path) -> str:
    """The imported folder keeps its own name; no ``日期_`` prefix is added."""
    name = Path(source).expanduser().name.strip()
    return validate_remote_name(name or "folder")


def import_file(
    *,
    source_path: str | Path,
    source_root: str | Path,
    progress: ProgressCallback | None = None,
    cancel: CancelCheck | threading.Event | None = None,
    overwrite: bool = False,
) -> ExportResult:
    """Copy one file from the selected USB drive into the workspace root."""
    source = ensure_source_in_drive(source_path, source_root)
    destination = ensure_workspace_ready(source_root)
    return copy_one(
        source,
        destination,
        progress=progress,
        cancel=cancel,
        overwrite=overwrite,
        filesystem=None,
        context=LOCAL_IMPORT,
    )


def import_tree(
    *,
    source_path: str | Path,
    source_root: str | Path,
    remote_name: str | None = None,
    progress: ProgressCallback | None = None,
    file_progress: FileProgress | None = None,
    cancel: CancelCheck | threading.Event | None = None,
    overwrite: bool = False,
    max_files: int = DEFAULT_MAX_FILES,
) -> TreeResult:
    """Copy one folder from the selected USB drive under the workspace root."""
    source = ensure_source_in_drive(source_path, source_root)
    destination = ensure_workspace_ready(source_root)
    name = (remote_name or "").strip() or default_folder_name(source)
    return export_tree(
        local_path=source,
        destination_root=destination,
        remote_name=name,
        filesystem=None,
        progress=progress,
        file_progress=file_progress,
        cancel=cancel,
        overwrite=overwrite,
        max_files=max_files,
        context=LOCAL_IMPORT,
    )
