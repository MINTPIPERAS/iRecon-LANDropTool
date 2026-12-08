"""Delete user-selected files inside the workspace, preferably to the Recycle Bin.

Only paths under :func:`workspace.workspace_root` are accepted, and the root
itself can never be removed. The Recycle Bin path uses ``SHFileOperationW`` with
``FOF_ALLOWUNDO``; permanent deletion is a separate explicit mode.
"""

from __future__ import annotations

import ctypes
import os
import shutil
import stat
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from irecon import workspace

FO_DELETE = 3
FOF_SILENT = 0x0004
FOF_NOCONFIRMATION = 0x0010
FOF_ALLOWUNDO = 0x0040
FOF_NOERRORUI = 0x0400

__all__ = [
    "DeleteResult",
    "delete_paths",
    "validate_delete_path",
]


class _SHFileOpStructW(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("wFunc", wintypes.UINT),
        ("pFrom", wintypes.LPCWSTR),
        ("pTo", wintypes.LPCWSTR),
        ("fFlags", ctypes.c_uint16),
        ("fAnyOperationsAborted", wintypes.BOOL),
        ("hNameMappings", ctypes.c_void_p),
        ("lpszProgressTitle", wintypes.LPCWSTR),
    ]


@dataclass(frozen=True, slots=True)
class DeleteResult:
    mode: str
    removed: tuple[str, ...]
    failed: tuple[dict[str, str], ...]


_ERROR_CODES = {
    0x71: "源和目标相同",
    0x72: "多个来源只能对应一个目标",
    0x73: "源和目标在不同目录",
    0x74: "不能删除根目录",
    0x75: "操作已取消",
    0x79: "拒绝访问",
    0x7A: "路径过长",
    0x7C: "路径无效",
}


def _normalized(path: str | Path) -> Path:
    text = str(path).strip()
    if not text:
        raise ValueError("路径不能为空")
    if any(ord(character) < 32 for character in text):
        raise ValueError("路径中不能包含控制字符")
    target = Path(text).expanduser()
    if not target.is_absolute():
        raise ValueError("必须使用绝对路径")
    return target


def _is_drive_root(path: Path) -> bool:
    drive, tail = os.path.splitdrive(str(path))
    return bool(drive) and tail.replace("/", "\\") in ("", "\\")


def _protected_roots() -> tuple[Path, ...]:
    """System locations that must never be deleted, even if the workspace is
    misconfigured. The mandatory workspace containment check runs first."""
    candidates = [
        Path(os.environ.get("SystemRoot", r"C:\Windows")),
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")),
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")),
        Path(os.environ.get("ProgramData", r"C:\ProgramData")),
        Path.home(),
    ]
    return tuple(candidate for candidate in candidates if str(candidate).strip())


def _reject_protected(path: Path) -> None:
    home = Path.home().resolve()
    for root in _protected_roots():
        try:
            protected = root.expanduser().resolve()
        except OSError:
            continue
        if protected == home:
            # Only the home directory itself (or a folder containing it) is
            # off-limits; working inside Downloads/Desktop is legitimate.
            if path == protected or protected.is_relative_to(path):
                raise ValueError(f"不能删除受保护的目录：{protected}")
            continue
        if (
            path == protected
            or path.is_relative_to(protected)
            or protected.is_relative_to(path)
        ):
            raise ValueError(f"不能删除受保护的目录：{protected}")


def validate_delete_path(path: str | Path) -> Path:
    """Validate one deletion target and return the absolute path to operate on."""
    target = _normalized(path)
    if not os.path.lexists(target):
        raise ValueError("文件或文件夹不存在")
    resolved = target.resolve()
    if not workspace.is_inside_workspace(resolved, allow_root=False):
        raise ValueError(f"只能操作指定目录内的文件：{workspace.workspace_root()}")
    if _is_drive_root(resolved):
        raise ValueError("不能删除盘符根目录")
    _reject_protected(resolved)
    return target


def _shell_delete(target: Path) -> None:
    """Move one path to the Recycle Bin and verify it disappeared."""
    if os.name != "nt":
        raise OSError("当前系统不支持回收站删除")

    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    shell32.SHFileOperationW.argtypes = [ctypes.POINTER(_SHFileOpStructW)]
    shell32.SHFileOperationW.restype = ctypes.c_int

    text = str(target)
    # ``SHFileOperationW`` wants a double-NUL-terminated list; one path needs
    # two trailing NUL characters.
    buffer = ctypes.create_unicode_buffer(text, len(text) + 2)
    operation = _SHFileOpStructW(
        hwnd=None,
        wFunc=FO_DELETE,
        pFrom=ctypes.cast(buffer, wintypes.LPCWSTR),
        pTo=None,
        fFlags=FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI,
        fAnyOperationsAborted=False,
        hNameMappings=None,
        lpszProgressTitle=None,
    )
    code = int(shell32.SHFileOperationW(ctypes.byref(operation)))
    if operation.fAnyOperationsAborted:
        raise OSError("操作已取消")
    if code:
        detail = _ERROR_CODES.get(code, f"错误代码 0x{code:X}")
        raise OSError(f"无法移入回收站：{detail}")
    if os.path.lexists(target):
        raise OSError("未能移入回收站，文件可能正在被其他程序使用")


def _rmtree_error(function, path, exc_info) -> None:  # type: ignore[no-untyped-def]
    """Clear the read-only flag once, then retry the failed rmtree step."""
    try:
        os.chmod(path, stat.S_IWRITE)
    except OSError:
        pass
    function(path)


def _permanent_delete(target: Path) -> None:
    if target.is_symlink():
        # Only the link itself is removed; never follow it into the target.
        try:
            target.unlink()
        except IsADirectoryError:
            os.rmdir(target)
        return
    if target.is_dir():
        shutil.rmtree(target, onerror=_rmtree_error)
        return
    os.remove(target)


def _deduplicate(targets: Iterable[Path]) -> list[Path]:
    """Drop children whose parent directory is already selected."""
    ordered = sorted(targets, key=lambda item: len(item.parts))
    kept: list[Path] = []
    for candidate in ordered:
        if any(
            candidate != parent
            and candidate.is_relative_to(parent)
            and parent.is_dir()
            for parent in kept
        ):
            continue
        kept.append(candidate)
    return kept


def delete_paths(paths: Iterable[str | Path], *, permanent: bool = False) -> DeleteResult:
    """Delete each path independently and report successes and failures."""
    requested = list(paths)
    if not requested:
        raise ValueError("请选择要删除的文件或文件夹")

    failed: list[dict[str, str]] = []
    validated: list[Path] = []
    seen: set[str] = set()
    for raw in requested:
        try:
            target = validate_delete_path(raw)
        except (ValueError, OSError) as exc:
            failed.append({"path": str(raw), "error": str(exc)})
            continue
        key = os.path.normcase(str(target))
        if key in seen:
            continue
        seen.add(key)
        validated.append(target)

    if permanent and os.name != "nt":
        raise ValueError("当前系统不支持永久删除")

    removed: list[str] = []
    for target in _deduplicate(validated):
        try:
            if permanent:
                _permanent_delete(target)
            else:
                _shell_delete(target)
            if os.path.lexists(target):
                raise OSError("删除后文件仍然存在")
        except (OSError, ValueError) as exc:
            failed.append({"path": str(target), "error": str(exc)})
        else:
            removed.append(str(target))

    return DeleteResult(
        mode="permanent" if permanent else "recycle",
        removed=tuple(removed),
        failed=tuple(failed),
    )
