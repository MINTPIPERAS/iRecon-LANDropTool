from __future__ import annotations

import time
from pathlib import Path

import pytest

import irecon.api.app as api
from irecon import scheduler
from irecon.config import AppConfig, DeviceConfig, ScheduleConfig
from irecon.transfer import ExportResult, TransferResult
from irecon.transfer.boundary import (
    ensure_source_in_transfer_root,
    ensure_transfer_root,
)


def test_boundary_accepts_root_itself_and_descendants(tmp_path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    child = root / "nested" / "file.bin"
    child.parent.mkdir()
    child.write_bytes(b"x")

    assert ensure_transfer_root(str(root)) == root.resolve()
    assert ensure_source_in_transfer_root(root, str(root)) == root.resolve()
    assert ensure_source_in_transfer_root(child, str(root)) == child.resolve()


def test_boundary_rejects_outside_and_similar_prefix(tmp_path) -> None:
    root = tmp_path / "userdata"
    root.mkdir()
    outside = tmp_path / "outside.bin"
    outside.write_bytes(b"x")
    similar = tmp_path / "userdata2"
    similar.mkdir()
    escaped = similar / "file.bin"
    escaped.write_bytes(b"x")

    with pytest.raises(ValueError, match="传输根目录"):
        ensure_source_in_transfer_root(outside, str(root))
    with pytest.raises(ValueError, match="传输根目录"):
        ensure_source_in_transfer_root(escaped, str(root))


def test_boundary_resolves_symlink_escape(tmp_path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside.bin"
    outside.write_bytes(b"x")
    link = root / "link.bin"
    try:
        link.symlink_to(outside)
    except OSError:
        pytest.skip("当前环境无法创建符号链接")

    with pytest.raises(ValueError, match="传输根目录"):
        ensure_source_in_transfer_root(link, str(root))


def test_boundary_requires_an_existing_root(tmp_path) -> None:
    with pytest.raises(ValueError, match="传输根目录不存在"):
        ensure_transfer_root(str(tmp_path / "missing"))


def _request(source: Path, **overrides) -> api.TransferRequest:
    values = {
        "host": "192.168.1.9",
        "username": "alice",
        "remote_dir": "/incoming",
        "local_path": str(source),
        "auth_method": "key",
    }
    values.update(overrides)
    return api.TransferRequest(**values)


def _wait_terminal(manager: api.TransferManager, task_id: str, timeout: float = 3.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        current = manager.get(task_id)
        if current is not None and current.status in api.TERMINAL_STATUSES:
            return
        time.sleep(0.01)
    raise AssertionError("任务未结束")


def test_transfer_manager_rejects_sources_outside_root(tmp_path, monkeypatch) -> None:
    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside.bin"
    outside.write_bytes(b"x")
    monkeypatch.setattr(api, "load_config", lambda: AppConfig(transfer_root=str(root)))
    manager = api.TransferManager(max_workers=1)
    try:
        with pytest.raises(ValueError, match="传输根目录"):
            manager.start(_request(outside))
    finally:
        manager.close()


def test_transfer_manager_retries_only_inside_current_root(tmp_path, monkeypatch) -> None:
    root = tmp_path / "root"
    root.mkdir()
    source = root / "payload.bin"
    source.write_bytes(b"payload")
    config = {"value": AppConfig(transfer_root=str(root))}
    monkeypatch.setattr(api, "load_config", lambda: config["value"])
    monkeypatch.setattr(
        api,
        "upload_file",
        lambda **kwargs: TransferResult(source, "/incoming/payload.bin", 7, "f" * 64, 0),
    )
    manager = api.TransferManager(max_workers=1)
    try:
        task = manager.start(_request(source))
        _wait_terminal(manager, task.task_id)

        new_root = tmp_path / "new-root"
        new_root.mkdir()
        config["value"] = AppConfig(transfer_root=str(new_root))
        with pytest.raises(ValueError, match="传输根目录"):
            manager.retry(task.task_id)
    finally:
        manager.close()


def test_usb_import_source_is_exempt_from_transfer_root(tmp_path, monkeypatch) -> None:
    root = tmp_path / "root"
    root.mkdir()
    usb_root = tmp_path / "usb"
    usb_root.mkdir()
    source = usb_root / "payload.bin"
    source.write_bytes(b"x")

    monkeypatch.setattr(api, "load_config", lambda: AppConfig(transfer_root=str(root)))
    monkeypatch.setattr(api.edition, "is_lab", lambda: True)
    monkeypatch.setattr(
        api.usb,
        "ensure_removable_root",
        lambda value: {"path": str(usb_root), "filesystem": "FAT32"},
    )
    monkeypatch.setattr(api, "ensure_source_in_drive", lambda *args: None)
    monkeypatch.setattr(api, "ensure_workspace_ready", lambda *args: None)
    monkeypatch.setattr(
        api,
        "import_file",
        lambda **kwargs: ExportResult(source, "/workspace/payload.bin", 1, 0),
    )
    manager = api.TransferManager(max_workers=1)
    try:
        task = manager.start(
            _request(source, target="usb_import", usb_root=str(usb_root)),
        )
        _wait_terminal(manager, task.task_id)
        assert task.status == "succeeded"
    finally:
        manager.close()


def _schedule(source: Path) -> ScheduleConfig:
    return ScheduleConfig(
        id="s1",
        source_path=str(source),
        device_id="d1",
        mode="daily",
        time="09:00",
    )


def test_scheduler_dispatch_rejects_sources_outside_root(tmp_path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside.bin"
    outside.write_bytes(b"x")
    item = _schedule(outside)
    config = AppConfig(
        transfer_root=str(root),
        devices=(
            DeviceConfig(
                id="d1", host="h", username="u", auth_method="key", remote_dir="/incoming"
            ),
        ),
        schedules=(item,),
    )

    with pytest.raises(ValueError, match="传输根目录"):
        scheduler.dispatch_schedule(object(), config, item)


def test_headless_schedule_rejects_sources_outside_root(tmp_path, monkeypatch) -> None:
    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside.bin"
    outside.write_bytes(b"x")
    item = _schedule(outside)
    config = AppConfig(
        transfer_root=str(root),
        devices=(
            DeviceConfig(
                id="d1", host="h", username="u", auth_method="key", remote_dir="/incoming"
            ),
        ),
        schedules=(item,),
    )
    recorded: list[tuple] = []
    monkeypatch.setattr(scheduler, "load_config", lambda: config)
    monkeypatch.setattr(
        scheduler,
        "save_run_result",
        lambda schedule_id, status, when=None: recorded.append((schedule_id, status)),
    )

    assert scheduler.run_once("s1") == 1
    assert recorded == [("s1", "failed")]
