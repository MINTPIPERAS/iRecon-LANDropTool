"""Time-window schedule math, dispatch and deadline cleanup."""

from __future__ import annotations

import threading
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from irecon import scheduler
from irecon.api import app as api
from irecon.config import AppConfig, DeviceConfig, ScheduleConfig
from irecon.transfer import TransferCancelled


@pytest.fixture(autouse=True)
def _skip_transfer_boundary(monkeypatch):
    """Time-window tests use synthetic source paths for scheduler math."""
    monkeypatch.setattr(
        scheduler,
        "ensure_source_in_transfer_root",
        lambda source, root: source,
    )


def window(**overrides) -> ScheduleConfig:
    values = {
        "id": "s1",
        "name": "窗口备份",
        "source_path": "C:/src/project",
        "recursive": True,
        "device_id": "d1",
        "remote_name": "{date}_project",
        "mode": "daily",
        "time": "22:00",
        "end_time": "06:00",
        "time_window": True,
    }
    values.update(overrides)
    return ScheduleConfig(**values)


def config_with(item: ScheduleConfig) -> AppConfig:
    return AppConfig(
        devices=(
            DeviceConfig(
                id="d1", host="192.168.1.9", username="lin",
                auth_method="key", remote_dir="/incoming",
            ),
        ),
        schedules=(item,),
    )


def test_window_config_requires_a_folder_and_distinct_end_time() -> None:
    window().validate()
    with pytest.raises(ValueError, match="文件夹"):
        window(recursive=False).validate()
    with pytest.raises(ValueError, match="不能相同"):
        window(end_time="22:00").validate()
    with pytest.raises(ValueError, match="HH:MM"):
        window(end_time="").validate()


def test_window_duration_and_bounds_cross_midnight() -> None:
    item = window()
    assert scheduler.window_duration(item) == timedelta(hours=8)
    start, end = scheduler.window_bounds(item, datetime(2026, 11, 6).date())
    assert (start, end) == (datetime(2026, 11, 6, 22), datetime(2026, 11, 7, 6))

    assert scheduler.active_window(item, datetime(2026, 11, 7, 1)) == (start, end)
    assert scheduler.active_window(item, datetime(2026, 11, 7, 6)) is None
    assert scheduler.active_window(item, datetime(2026, 11, 7, 22)) == (
        datetime(2026, 11, 7, 22), datetime(2026, 11, 8, 6)
    )


def test_window_due_and_missed_semantics() -> None:
    item = window()
    now = datetime(2026, 11, 7, 1)
    start = datetime(2026, 11, 6, 22)
    assert scheduler.due_at(item, now) == start
    assert scheduler.next_run_at(item, now) == datetime(2026, 11, 7, 22)

    ran = replace(item, last_run_at="2026-11-06T22:00:05")
    assert scheduler.due_at(ran, now) is None

    after = datetime(2026, 11, 7, 7)
    assert scheduler.is_missed(item, after) is True
    assert scheduler.is_missed(ran, after) is False


def test_weekly_window_uses_the_start_day_weekday() -> None:
    # 2026-11-05 is a Thursday.
    item = window(mode="weekly", weekdays=(3,))
    start, end = scheduler.window_bounds(item, datetime(2026, 11, 5).date())
    assert scheduler.active_window(item, datetime(2026, 11, 6, 1)) == (start, end)
    assert scheduler.active_window(item, datetime(2026, 11, 6, 6)) is None
    assert scheduler.next_run_at(item, datetime(2026, 11, 6, 7)) == datetime(2026, 11, 12, 22)


def test_dispatch_window_resolves_name_once_and_sets_deadline(monkeypatch) -> None:
    item = window()
    config = config_with(item)
    now = datetime(2026, 11, 7, 1, 0)
    captured: dict[str, object] = {}

    class FakeTask:
        task_id = "task-1"

    class FakeManager:
        def start(self, request, *, source="manual"):
            captured["request"] = request
            captured["source"] = source
            return FakeTask()

    class FakeThread:
        def __init__(self, *, target, args, daemon):
            captured["thread_target"] = target
            captured["thread_args"] = args

        def start(self) -> None:
            pass

    monkeypatch.setattr(scheduler, "save_run_result", lambda *args: captured.setdefault("run", args))
    monkeypatch.setattr(scheduler.threading, "Thread", FakeThread)

    scheduler.dispatch_schedule(FakeManager(), config, item, now=now)

    request = captured["request"]
    assert request.remote_name == "2026-11-06_project"
    assert request.recursive is True
    assert captured["thread_target"] is scheduler._watch_window
    args = captured["thread_args"]
    assert args[3] == datetime(2026, 11, 7, 6, 0)
    assert args[4] == "/incoming/2026-11-06_project"


def test_immediate_window_uses_a_full_duration_from_now(monkeypatch) -> None:
    item = window()
    config = config_with(item)
    now = datetime(2026, 11, 7, 10, 0)
    captured: dict[str, object] = {}

    class FakeTask:
        task_id = "task-1"

    class FakeManager:
        def start(self, request, *, source="manual"):
            captured["request"] = request
            return FakeTask()

    class FakeThread:
        def __init__(self, *, target, args, daemon):
            captured["args"] = args

        def start(self) -> None:
            pass

    monkeypatch.setattr(scheduler, "save_run_result", lambda *args: None)
    monkeypatch.setattr(scheduler.threading, "Thread", FakeThread)

    scheduler.dispatch_schedule(FakeManager(), config, item, immediate=True, now=now)

    assert captured["request"].remote_name == "2026-11-07_project"
    assert captured["args"][3] == now + timedelta(hours=8)


class _StopTask:
    def __init__(self, status: str = "running") -> None:
        self.task_id = "task-1"
        self.status = status
        self.condition = threading.Condition()


class _StopManager:
    def __init__(self, task: _StopTask) -> None:
        self.task = task
        self.cancel_reasons: list[str] = []
        self.cleanup: dict[str, object] | None = None

    def get(self, task_id: str):
        return self.task if task_id == self.task.task_id else None

    def cancel(self, task_id: str, reason: str = "user"):
        self.cancel_reasons.append(reason)
        self.task.status = "cancelled"

    def record_window_cleanup(self, task_id: str, **kwargs):
        self.cleanup = kwargs


def test_watch_window_cancels_at_deadline_and_cleans_parts(monkeypatch) -> None:
    task = _StopTask()
    manager = _StopManager(task)
    saved: list[tuple] = []
    cleaned: list[object] = []

    def fake_cleanup(device, password, root):
        cleaned.append(root)
        return 3

    monkeypatch.setattr(scheduler, "_cleanup_target", fake_cleanup)
    monkeypatch.setattr(scheduler, "save_run_result", lambda *args: saved.append(args))

    scheduler._watch_window(
        manager,
        task,
        "s1",
        datetime.now() - timedelta(seconds=1),
        "/incoming/2026-11-06_project",
        SimpleNamespace(),
        None,
    )

    assert manager.cancel_reasons == ["window_expired"]
    assert cleaned == ["/incoming/2026-11-06_project"]
    assert manager.cleanup == {
        "root": "/incoming/2026-11-06_project",
        "removed": 3,
        "error": None,
    }
    assert saved[-1][:2] == ("s1", "cancelled")


def test_watch_window_does_not_clean_when_finished_early(monkeypatch) -> None:
    task = _StopTask("succeeded")
    manager = _StopManager(task)
    saved: list[tuple] = []

    def unexpected_cleanup(*args):
        raise AssertionError("cleanup must not run after a successful window")

    monkeypatch.setattr(scheduler, "_cleanup_target", unexpected_cleanup)
    monkeypatch.setattr(scheduler, "save_run_result", lambda *args: saved.append(args))

    scheduler._watch_window(
        manager,
        task,
        "s1",
        datetime.now() + timedelta(hours=1),
        "/incoming/2026-11-07_project",
        SimpleNamespace(),
        None,
    )

    assert manager.cancel_reasons == []
    assert manager.cleanup is None
    assert saved[-1][:2] == ("s1", "succeeded")


def test_headless_window_expires_then_cleans_target(tmp_path, monkeypatch) -> None:
    source = tmp_path / "project"
    source.mkdir()
    (source / "a.txt").write_bytes(b"x")
    item = window(source_path=str(source))
    config = config_with(item)
    now = datetime.now()
    cleaned: list[str] = []
    saved: list[tuple] = []
    uploaded: dict[str, object] = {}

    def fake_upload_tree(**kwargs):
        uploaded.update(kwargs)
        cancel = kwargs["cancel"]
        assert cancel.wait(2), "deadline did not cancel the upload"
        raise TransferCancelled("传输已取消")

    def fake_cleanup(device, password, root):
        cleaned.append(root)
        return 2

    monkeypatch.setattr(scheduler, "load_config", lambda: config)
    monkeypatch.setattr(
        scheduler,
        "window_bounds",
        lambda sched, day: (now - timedelta(seconds=1), now + timedelta(milliseconds=150)),
    )
    monkeypatch.setattr(scheduler, "upload_tree", fake_upload_tree)
    monkeypatch.setattr(scheduler, "_cleanup_target", fake_cleanup)
    monkeypatch.setattr(scheduler, "save_run_result", lambda *args: saved.append(args))
    monkeypatch.setattr(scheduler, "delete_task", lambda *args: None)

    assert scheduler.run_once("s1") == 1
    assert uploaded["remote_name"] == f"{now.date().isoformat()}_project"
    assert cleaned == [f"/incoming/{now.date().isoformat()}_project"]
    assert saved[0][:2] == ("s1", "running")
    assert saved[-1][:2] == ("s1", "cancelled")


def test_window_expiry_cancel_marks_task_and_cleanup_result(tmp_path, monkeypatch) -> None:
    source = tmp_path / "big.bin"
    source.write_bytes(b"0" * 1024)
    started = threading.Event()

    def fake_upload_file(**kwargs):
        cancel = kwargs["cancel"]
        started.set()
        assert cancel.wait(2), "cancel event not delivered"
        raise TransferCancelled("传输已取消")

    monkeypatch.setattr(api, "upload_file", fake_upload_file)
    manager = api.TransferManager(max_workers=1)
    try:
        request = api.TransferRequest(**{
            "host": "192.168.1.9", "port": 22, "username": "lin",
            "remote_dir": "/incoming", "local_path": str(source),
            "auth_method": "key",
        })
        task = manager.start(request)
        assert started.wait(2)
        manager.cancel(task.task_id, reason="window_expired")
        for _ in range(100):
            with task.condition:
                if task.status == "cancelled":
                    break
            threading.Event().wait(0.02)
        assert task.status == "cancelled"
        assert task.error_code == "window_expired"
        manager.record_window_cleanup(
            task.task_id, root="/incoming/window", removed=2, error=None
        )
        snapshot = manager.get(task.task_id).snapshot()
        assert snapshot["result"]["window_cleanup"] == {
            "root": "/incoming/window",
            "removed": 2,
            "error": None,
        }
        assert "已清理" in snapshot["message"]
    finally:
        manager.close()
