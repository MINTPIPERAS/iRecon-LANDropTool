"""Windows removable-drive discovery and safe ejection.

The app is packaged for Windows only, so these helpers use the Win32 API
directly instead of depending on a platform abstraction. File copying lives in
:mod:`irecon.transfer.export`; this module only answers "which drives are
removable" and "can this one be ejected safely".
"""

from __future__ import annotations

import ctypes
import os
import re
from ctypes import wintypes
from typing import Any

DRIVE_REMOVABLE = 2

# Keep a little room free on the target so the filesystem can finish its own
# bookkeeping (and so a nearly full drive does not fail halfway through a file).
RESERVE_BYTES = 64 * 1024 * 1024

# DeviceIoControl control codes used by the eject sequence.
FSCTL_LOCK_VOLUME = 0x00090018
FSCTL_DISMOUNT_VOLUME = 0x00090020
IOCTL_STORAGE_MEDIA_REMOVAL = 0x00202004
IOCTL_STORAGE_EJECT_MEDIA = 0x00202008

GENERIC_READ = 0x80000000
GENERIC_WRITE = 0x40000000
FILE_SHARE_READ = 0x00000001
FILE_SHARE_WRITE = 0x00000002
OPEN_EXISTING = 3
_INVALID_HANDLE = ctypes.c_void_p(-1).value


def _kernel32() -> Any:
    """Load kernel32 with explicit prototypes.

    Passing Python strings to an unprototyped Win32 function works on 64-bit
    by accident, but breaks for pointer-sized return values. Setting the
    signatures here keeps the calls correct and makes the test seams explicit.
    """
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetLogicalDrives.restype = wintypes.DWORD
    kernel32.GetLogicalDrives.argtypes = []
    kernel32.GetDriveTypeW.argtypes = [wintypes.LPCWSTR]
    kernel32.GetDriveTypeW.restype = wintypes.UINT
    kernel32.GetVolumeInformationW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.LPWSTR,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(wintypes.DWORD),
        wintypes.LPWSTR,
        wintypes.DWORD,
    ]
    kernel32.GetVolumeInformationW.restype = wintypes.BOOL
    kernel32.GetDiskFreeSpaceExW.argtypes = [
        wintypes.LPCWSTR,
        ctypes.POINTER(ctypes.c_ulonglong),
        ctypes.POINTER(ctypes.c_ulonglong),
        ctypes.POINTER(ctypes.c_ulonglong),
    ]
    kernel32.GetDiskFreeSpaceExW.restype = wintypes.BOOL
    kernel32.CreateFileW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    kernel32.CreateFileW.restype = wintypes.HANDLE
    kernel32.DeviceIoControl.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
        wintypes.LPVOID,
    ]
    kernel32.DeviceIoControl.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    return kernel32


def _volume_info(kernel32: Any, root: str) -> dict[str, Any] | None:
    """Read label/filesystem/capacity; ``None`` means the drive is not ready."""
    volume_name = ctypes.create_unicode_buffer(261)
    filesystem = ctypes.create_unicode_buffer(261)
    serial = wintypes.DWORD()
    max_component = wintypes.DWORD()
    flags = wintypes.DWORD()
    if not kernel32.GetVolumeInformationW(
        root,
        volume_name,
        len(volume_name),
        ctypes.byref(serial),
        ctypes.byref(max_component),
        ctypes.byref(flags),
        filesystem,
        len(filesystem),
    ):
        return None

    free = ctypes.c_ulonglong()
    total = ctypes.c_ulonglong()
    total_free = ctypes.c_ulonglong()
    if not kernel32.GetDiskFreeSpaceExW(
        root,
        ctypes.byref(free),
        ctypes.byref(total),
        ctypes.byref(total_free),
    ):
        return None

    return {
        "path": root,
        "letter": root[:2].upper(),
        "label": volume_name.value.strip(),
        "filesystem": filesystem.value.strip(),
        "total": int(total.value),
        "free": int(free.value),
    }


def list_removable_drives() -> list[dict[str, Any]]:
    """Return ready ``DRIVE_REMOVABLE`` roots with label and free space.

    Empty card readers and drives that are still mounting are skipped because
    ``GetVolumeInformationW`` fails for them.
    """
    if os.name != "nt":
        return []
    try:
        kernel32 = _kernel32()
        mask = int(kernel32.GetLogicalDrives())
    except (AttributeError, OSError):
        return []

    drives: list[dict[str, Any]] = []
    for index in range(26):
        if not mask & (1 << index):
            continue
        root = f"{chr(ord('A') + index)}:\\"
        try:
            drive_type = int(kernel32.GetDriveTypeW(root))
        except (AttributeError, OSError):
            continue
        if drive_type != DRIVE_REMOVABLE:
            continue
        info = _volume_info(kernel32, root)
        if info is not None:
            drives.append(info)
    return drives


def normalize_root(path: str | None) -> str:
    """Normalize a user/API supplied destination to an absolute root path.

    ``Path("F:")`` means "current directory on F:" on Windows, so the trailing
    separator must be restored before calling ``abspath``.
    """
    text = (path or "").strip()
    if not text:
        raise ValueError("请选择 U 盘")
    if any(ord(character) < 32 for character in text):
        raise ValueError("U 盘路径中不能包含控制字符")
    drive_root = re.fullmatch(r"([A-Za-z]):[\\/]?", text)
    if drive_root:
        text = f"{drive_root.group(1).upper()}:\\"
    if not os.path.isabs(text):
        raise ValueError("U 盘路径必须是绝对路径")
    return os.path.abspath(text)


def ensure_removable_root(path: str | None) -> dict[str, Any]:
    """Validate that ``path`` is a currently attached removable drive root.

    This is the write-boundary check for the loopback API: export tasks may
    only write to drives that the UI could have listed.
    """
    normalized = normalize_root(path)
    wanted = os.path.normcase(normalized)
    for drive in list_removable_drives():
        candidate = os.path.normcase(
            os.path.abspath(str(drive.get("path") or ""))
        )
        if candidate == wanted:
            return {**drive, "path": normalized}
    raise ValueError("所选 U 盘未连接或不是可移动盘")


def _win_error(prefix: str) -> str:
    code = ctypes.get_last_error()
    try:
        detail = ctypes.FormatError(code).strip()
    except (AttributeError, OSError):
        detail = ""
    suffix = f"：{detail}" if detail else ""
    return f"{prefix}（错误 {code}{suffix}）"


def _device_io(
    kernel32: Any,
    handle: int,
    control: int,
    in_buffer: Any = None,
    in_size: int = 0,
) -> None:
    returned = wintypes.DWORD()
    ok = kernel32.DeviceIoControl(
        handle,
        control,
        in_buffer,
        in_size,
        None,
        0,
        ctypes.byref(returned),
        None,
    )
    if ok:
        return
    if control == FSCTL_LOCK_VOLUME:
        raise ValueError("U 盘正在被其他程序使用，请关闭相关文件后重试")
    if control == IOCTL_STORAGE_EJECT_MEDIA:
        raise ValueError(
            "该 U 盘不支持安全弹出，请在 Windows 任务栏中选择「安全删除硬件」"
        )
    raise ValueError(_win_error("安全弹出失败"))


def eject_drive(path: str | None) -> str:
    """Flush, lock, dismount and eject a removable drive.

    The volume handle is opened directly so Windows flushes its write cache on
    dismount. A drive held open by another program fails at the lock step with
    a user-facing message instead of being force-unmounted.
    """
    drive = ensure_removable_root(path)
    root = str(drive["path"])
    if os.name != "nt":
        raise ValueError("仅 Windows 支持安全弹出 U 盘")

    letter = root[0].upper()
    volume = rf"\\.\{letter}:"
    kernel32 = _kernel32()
    handle = kernel32.CreateFileW(
        volume,
        GENERIC_READ | GENERIC_WRITE,
        FILE_SHARE_READ | FILE_SHARE_WRITE,
        None,
        OPEN_EXISTING,
        0,
        None,
    )
    if not handle or handle == _INVALID_HANDLE:
        raise ValueError(_win_error("无法打开 U 盘"))
    try:
        _device_io(kernel32, handle, FSCTL_LOCK_VOLUME)
        _device_io(kernel32, handle, FSCTL_DISMOUNT_VOLUME)
        prevent_removal = ctypes.c_ubyte(0)
        _device_io(
            kernel32,
            handle,
            IOCTL_STORAGE_MEDIA_REMOVAL,
            ctypes.byref(prevent_removal),
            ctypes.sizeof(prevent_removal),
        )
        _device_io(kernel32, handle, IOCTL_STORAGE_EJECT_MEDIA)
    finally:
        kernel32.CloseHandle(handle)
    return root
