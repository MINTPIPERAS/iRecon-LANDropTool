from __future__ import annotations

import ctypes
import os

import pytest

from irecon import usb


def test_normalize_root_keeps_absolute_path(tmp_path) -> None:
    assert usb.normalize_root(str(tmp_path)) == os.path.abspath(tmp_path)


def test_normalize_root_restores_drive_root_separator() -> None:
    if os.name != "nt":
        pytest.skip("Windows drive letters only")
    assert usb.normalize_root("f:") == "F:\\"
    assert usb.normalize_root("F:/") == "F:\\"


def test_normalize_root_rejects_empty_and_relative_paths() -> None:
    with pytest.raises(ValueError, match="请选择"):
        usb.normalize_root("")
    with pytest.raises(ValueError, match="绝对路径"):
        usb.normalize_root("relative/path")


def test_ensure_removable_root_accepts_listed_drive(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(
        usb,
        "list_removable_drives",
        lambda: [{"path": str(tmp_path), "label": "TEST", "filesystem": "exFAT"}],
    )
    drive = usb.ensure_removable_root(str(tmp_path))
    assert drive["path"] == str(tmp_path)
    assert drive["label"] == "TEST"


def test_ensure_removable_root_rejects_unlisted_path(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(
        usb,
        "list_removable_drives",
        lambda: [{"path": str(tmp_path), "filesystem": "exFAT"}],
    )
    with pytest.raises(ValueError, match="未连接或不是可移动盘"):
        usb.ensure_removable_root(str(tmp_path / "sub"))


class FakeKernel32:
    def __init__(self, fail_control: int | None = None, handle: int = 42) -> None:
        self.calls: list[object] = []
        self.fail_control = fail_control
        self.handle = handle
        self.closed = False

    def CreateFileW(self, *args):  # noqa: N802 - mirrors the Win32 name
        self.calls.append("open")
        return self.handle

    def DeviceIoControl(self, handle, control, *args):  # noqa: N802
        self.calls.append(control)
        return 0 if control == self.fail_control else 1

    def CloseHandle(self, handle):  # noqa: N802
        self.closed = True
        return 1


def test_eject_drive_runs_the_full_sequence(monkeypatch) -> None:
    fake = FakeKernel32()
    monkeypatch.setattr(usb, "ensure_removable_root", lambda path: {"path": "F:\\"})
    monkeypatch.setattr(usb, "_kernel32", lambda: fake)

    assert usb.eject_drive("F:\\") == "F:\\"
    assert fake.calls == [
        "open",
        usb.FSCTL_LOCK_VOLUME,
        usb.FSCTL_DISMOUNT_VOLUME,
        usb.IOCTL_STORAGE_MEDIA_REMOVAL,
        usb.IOCTL_STORAGE_EJECT_MEDIA,
    ]
    assert fake.closed


def test_eject_drive_reports_a_busy_drive(monkeypatch) -> None:
    fake = FakeKernel32(fail_control=usb.FSCTL_LOCK_VOLUME)
    monkeypatch.setattr(usb, "ensure_removable_root", lambda path: {"path": "F:\\"})
    monkeypatch.setattr(usb, "_kernel32", lambda: fake)

    with pytest.raises(ValueError, match="正在被其他程序使用"):
        usb.eject_drive("F:\\")
    assert fake.closed


def test_eject_drive_reports_an_unopenable_drive(monkeypatch) -> None:
    fake = FakeKernel32(handle=0)
    monkeypatch.setattr(usb, "ensure_removable_root", lambda path: {"path": "F:\\"})
    monkeypatch.setattr(usb, "_kernel32", lambda: fake)

    with pytest.raises(ValueError, match="无法打开 U 盘"):
        usb.eject_drive("F:\\")


class FakeDriveKernel32:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def GetLogicalDrives(self):  # noqa: N802
        # C: and F: exist; only F: is removable.
        return (1 << 2) | (1 << 5)

    def GetDriveTypeW(self, root):  # noqa: N802
        self.calls.append(root)
        return usb.DRIVE_REMOVABLE if root.startswith("F:") else 3

    def GetVolumeInformationW(
        self, root, name, name_size, serial, max_component, flags, filesystem, fs_size
    ):  # noqa: N802
        name.value = "KINGSTON"
        filesystem.value = "exFAT"
        return 1

    def GetDiskFreeSpaceExW(self, root, free, total, total_free):  # noqa: N802
        ctypes.cast(free, ctypes.POINTER(ctypes.c_ulonglong)).contents.value = 8 * 1024**3
        ctypes.cast(total, ctypes.POINTER(ctypes.c_ulonglong)).contents.value = 32 * 1024**3
        ctypes.cast(
            total_free, ctypes.POINTER(ctypes.c_ulonglong)
        ).contents.value = 8 * 1024**3
        return 1


def test_list_removable_drives_filters_by_drive_type(monkeypatch) -> None:
    if os.name != "nt":
        pytest.skip("Win32 drive enumeration only")
    fake = FakeDriveKernel32()
    monkeypatch.setattr(usb, "_kernel32", lambda: fake)

    drives = usb.list_removable_drives()

    assert drives == [
        {
            "path": "F:\\",
            "letter": "F:",
            "label": "KINGSTON",
            "filesystem": "exFAT",
            "total": 32 * 1024**3,
            "free": 8 * 1024**3,
        }
    ]
    assert "C:\\" in fake.calls and "F:\\" in fake.calls
