"""Timed transfers: schedule math, Windows task registration, headless runs.

Three paths can execute a schedule, and they must never overlap:

- the in-app loop (the service is running, progress visible in the UI);
- ``irecon-service.exe --run-schedule <id>`` started by Task Scheduler;
- the explicit "run now" button.

The first two contend on ``run.lock``: the running service holds it for its whole
lifetime, so the scheduled process skips a run instead of duplicating it.
"""

from __future__ import annotations

import logging
import os
import posixpath
import subprocess
import sys
import threading
import time
from dataclasses import replace
from datetime import date, datetime, time as clock_time, timedelta
from pathlib import Path
from typing import Callable, Sequence

from irecon import credentials, hostkeys
from irecon.config import (
    WEEKDAY_NAMES,
    AppConfig,
    ScheduleConfig,
    app_data_dir,
    load_config,
    parse_schedule_time,
    save_config,
)
from irecon.transfer import (
    TransferCancelled,
    TransferError,
    cleanup_remote_parts,
    upload_file,
    upload_tree,
)
from irecon.transfer.boundary import ensure_source_in_transfer_root
from irecon.transfer.naming import resolve_remote_name

logger = logging.getLogger(__name__)

TICK_SECONDS = 30
DUE_GRACE = timedelta(minutes=5)
TASK_PREFIX = "iRecon-"
RUN_LOCK_NAME = "run.lock"
TERMINAL_STATUSES = ("succeeded", "partial", "failed", "cancelled")

# Serializes read-modify-write of config.json between the API and the scheduler.
_CONFIG_LOCK = threading.Lock()

if os.name == "nt":  # pragma: no cover - platform import
    import msvcrt


def config_lock() -> threading.Lock:
    return _CONFIG_LOCK


# --------------------------------------------------------------------------- #
# Schedule math
# --------------------------------------------------------------------------- #


def _scheduled_datetime(day: date, schedule: ScheduleConfig) -> datetime:
    hour, minute = parse_schedule_time(schedule.time)
    return datetime.combine(day, clock_time(hour, minute))


def _previous_occurrence(schedule: ScheduleConfig, now: datetime) -> datetime | None:
    if schedule.mode == "once":
        try:
            day = date.fromisoformat(schedule.date)
        except ValueError:
            return None
        candidate = _scheduled_datetime(day, schedule)
        return candidate if candidate <= now else None
    if schedule.mode == "daily":
        today = _scheduled_datetime(now.date(), schedule)
        return today if today <= now else today - timedelta(days=1)
    if schedule.mode == "weekly":
        for offset in range(0, 8):
            day = now.date() - timedelta(days=offset)
            if day.weekday() not in schedule.weekdays:
                continue
            candidate = _scheduled_datetime(day, schedule)
            if candidate <= now:
                return candidate
    return None


def window_duration(schedule: ScheduleConfig) -> timedelta:
    """Length of a daily/weekly/once time window (up to 24 hours)."""
    start_hour, start_minute = parse_schedule_time(schedule.time)
    end_hour, end_minute = parse_schedule_time(schedule.end_time)
    start = start_hour * 60 + start_minute
    end = end_hour * 60 + end_minute
    if end <= start:
        end += 24 * 60
    return timedelta(minutes=end - start)


def window_bounds(schedule: ScheduleConfig, start_day: date) -> tuple[datetime, datetime]:
    """Window bounds for a window whose start date is ``start_day``."""
    start_hour, start_minute = parse_schedule_time(schedule.time)
    start = datetime.combine(start_day, clock_time(start_hour, start_minute))
    return start, start + window_duration(schedule)


def _day_matches(schedule: ScheduleConfig, day: date) -> bool:
    if schedule.mode == "daily":
        return True
    if schedule.mode == "weekly":
        return day.weekday() in schedule.weekdays
    if schedule.mode == "once":
        try:
            return day == date.fromisoformat(schedule.date)
        except ValueError:
            return False
    return False


def active_window(
    schedule: ScheduleConfig, now: datetime | None = None
) -> tuple[datetime, datetime] | None:
    """Return the window containing ``now``, including a previous-day start."""
    if not schedule.time_window:
        return None
    current = now or datetime.now()
    for offset in (0, 1):
        day = current.date() - timedelta(days=offset)
        if not _day_matches(schedule, day):
            continue
        start, end = window_bounds(schedule, day)
        if start <= current < end:
            return start, end
    return None


def next_window_start(
    schedule: ScheduleConfig, now: datetime | None = None
) -> datetime | None:
    current = now or datetime.now()
    if schedule.mode == "once":
        try:
            day = date.fromisoformat(schedule.date)
        except ValueError:
            return None
        start, _ = window_bounds(schedule, day)
        return start if start > current else None
    for offset in range(0, 9):
        day = current.date() + timedelta(days=offset)
        if not _day_matches(schedule, day):
            continue
        start, _ = window_bounds(schedule, day)
        if start > current:
            return start
    return None


def next_run_at(schedule: ScheduleConfig, now: datetime | None = None) -> datetime | None:
    """The next moment this schedule fires, or ``None`` for a used-up once task."""
    current = now or datetime.now()
    if schedule.time_window:
        return next_window_start(schedule, current)
    if schedule.mode == "once":
        try:
            day = date.fromisoformat(schedule.date)
        except ValueError:
            return None
        candidate = _scheduled_datetime(day, schedule)
        return candidate if candidate > current else None
    if schedule.mode == "daily":
        candidate = _scheduled_datetime(current.date(), schedule)
        return candidate if candidate > current else candidate + timedelta(days=1)
    if schedule.mode == "weekly":
        for offset in range(0, 8):
            day = current.date() + timedelta(days=offset)
            if day.weekday() not in schedule.weekdays:
                continue
            candidate = _scheduled_datetime(day, schedule)
            if candidate > current:
                return candidate
    return None


def _last_run(schedule: ScheduleConfig) -> datetime | None:
    if not schedule.last_run_at:
        return None
    try:
        return datetime.fromisoformat(schedule.last_run_at)
    except ValueError:
        return None


def due_at(schedule: ScheduleConfig, now: datetime | None = None) -> datetime | None:
    """The latest scheduled moment that has not been recorded as started."""
    current = now or datetime.now()
    if schedule.time_window:
        active = active_window(schedule, current)
        if active is None:
            return None
        occurrence = active[0]
    else:
        occurrence = _previous_occurrence(schedule, current)
    if occurrence is None:
        return None
    last = _last_run(schedule)
    if last is not None and last >= occurrence:
        return None
    return occurrence


def is_missed(schedule: ScheduleConfig, now: datetime | None = None) -> bool:
    """True when a scheduled moment slipped past the in-app grace window."""
    current = now or datetime.now()
    if schedule.time_window:
        if active_window(schedule, current) is not None:
            return False
        latest: datetime | None = None
        for offset in range(0, 8):
            day = current.date() - timedelta(days=offset)
            if not _day_matches(schedule, day):
                continue
            start, end = window_bounds(schedule, day)
            if start <= current:
                latest = start
                if end < current:
                    break
                return False
        if latest is None:
            return False
        last = _last_run(schedule)
        return last is None or last < latest
    occurrence = due_at(schedule, current)
    return occurrence is not None and current - occurrence > DUE_GRACE


# --------------------------------------------------------------------------- #
# Windows Task Scheduler
# --------------------------------------------------------------------------- #


def task_name(schedule_id: str) -> str:
    return f"{TASK_PREFIX}{schedule_id[:8]}"


def _executable() -> Path:
    return Path(sys.executable)


def task_command(schedule: ScheduleConfig) -> str:
    return f'"{_executable()}" --run-schedule {schedule.id}'


def _system_short_date(day: date) -> str:
    """Format a date the way this Windows locale's ``schtasks /SD`` expects.

    English systems want MM/DD/YYYY while Chinese ones want YYYY/MM/DD, so ask
    the system for its short-date format instead of guessing.
    """
    fallback = day.strftime("%Y/%m/%d")
    if os.name != "nt":
        return fallback
    try:
        import ctypes
        from ctypes import wintypes
    except ImportError:  # pragma: no cover - non-Windows
        return fallback

    class SystemTime(ctypes.Structure):
        _fields_ = [
            ("wYear", wintypes.WORD),
            ("wMonth", wintypes.WORD),
            ("wDayOfWeek", wintypes.WORD),
            ("wDay", wintypes.WORD),
            ("wHour", wintypes.WORD),
            ("wMinute", wintypes.WORD),
            ("wSecond", wintypes.WORD),
            ("wMilliseconds", wintypes.WORD),
        ]

    system_time = SystemTime(day.year, day.month, 0, day.day, 0, 0, 0, 0)
    buffer = ctypes.create_unicode_buffer(64)
    kernel32 = ctypes.windll.kernel32
    kernel32.GetDateFormatW.argtypes = [
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.POINTER(SystemTime),
        wintypes.LPCWSTR,
        wintypes.LPWSTR,
        ctypes.c_int,
    ]
    kernel32.GetDateFormatW.restype = ctypes.c_int
    written = kernel32.GetDateFormatW(
        0,  # LOCALE_USER_DEFAULT
        0x00000001,  # DATE_SHORTDATE
        ctypes.byref(system_time),
        None,
        buffer,
        len(buffer),
    )
    return buffer.value if written else fallback


def build_create_args(schedule: ScheduleConfig) -> list[str]:
    args = [
        "schtasks",
        "/Create",
        "/TN",
        task_name(schedule.id),
        "/TR",
        task_command(schedule),
        "/F",
        "/SC",
    ]
    if schedule.mode == "once":
        day = date.fromisoformat(schedule.date)
        args += ["ONCE", "/SD", _system_short_date(day), "/ST", schedule.time]
    elif schedule.mode == "daily":
        args += ["DAILY", "/ST", schedule.time]
    else:
        days = ",".join(
            WEEKDAY_NAMES[day].upper() for day in sorted(set(schedule.weekdays))
        )
        args += ["WEEKLY", "/D", days, "/ST", schedule.time]
    return args


def build_delete_args(schedule_id: str) -> list[str]:
    return ["schtasks", "/Delete", "/TN", task_name(schedule_id), "/F"]


def _decode_console(data: bytes) -> str:
    """Console tools answer in the OEM code page, not necessarily UTF-8."""
    for encoding in ("utf-8", "gbk", "mbcs"):
        try:
            return data.decode(encoding)
        except (UnicodeDecodeError, LookupError):
            continue
    return data.decode("utf-8", errors="replace")


def _run_schtasks(args: list[str]) -> tuple[int, str]:
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    try:
        completed = subprocess.run(
            args,
            capture_output=True,
            timeout=20,
            creationflags=creationflags,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return 1, str(exc)
    return completed.returncode, _decode_console(completed.stdout + completed.stderr)


def system_tasks_supported() -> bool:
    """Only a packaged sidecar may register tasks; tests/dev opt in explicitly."""
    if os.name != "nt":
        return False
    return bool(getattr(sys, "frozen", False)) or os.environ.get(
        "IRECON_ENABLE_SCHTASKS"
    ) == "1"


def _managed_task_names(runner: Callable[[list[str]], tuple[int, str]]) -> set[str]:
    code, output = runner(["schtasks", "/Query", "/FO", "CSV", "/NH"])
    if code != 0:
        return set()
    names: set[str] = set()
    for line in output.splitlines():
        if not line.strip():
            continue
        name = line.split(",")[0].strip().strip('"')
        if name.startswith(TASK_PREFIX):
            names.add(name)
    return names


def sync_tasks(
    schedules: Sequence[ScheduleConfig],
    runner: Callable[[list[str]], tuple[int, str]] | None = None,
) -> list[dict[str, object]]:
    """Mirror the enabled schedules into Windows Task Scheduler."""
    runner = runner or _run_schtasks
    if not system_tasks_supported():
        return [
            {
                "id": schedule.id,
                "task": task_name(schedule.id),
                "ok": False,
                "error": "开发模式不注册系统任务",
            }
            for schedule in schedules
        ]

    desired = {task_name(item.id): item for item in schedules if item.enabled}
    statuses: list[dict[str, object]] = []

    for name in sorted(_managed_task_names(runner) - set(desired)):
        code, output = runner(["schtasks", "/Delete", "/TN", name, "/F"])
        if code != 0:
            logger.warning("删除系统任务 %s 失败：%s", name, output.strip()[:300])

    for schedule in schedules:
        if not schedule.enabled:
            statuses.append(
                {"id": schedule.id, "task": task_name(schedule.id), "ok": True, "error": None}
            )
            continue
        code, output = runner(build_create_args(schedule))
        statuses.append(
            {
                "id": schedule.id,
                "task": task_name(schedule.id),
                "ok": code == 0,
                "error": None if code == 0 else output.strip()[:500],
            }
        )
        if code != 0:
            logger.warning("注册系统任务失败 %s：%s", schedule.id, output.strip()[:300])
    return statuses


def delete_task(schedule_id: str, runner: Callable[[list[str]], tuple[int, str]] | None = None) -> None:
    if not system_tasks_supported():
        return
    (runner or _run_schtasks)(build_delete_args(schedule_id))


# --------------------------------------------------------------------------- #
# Running schedules
# --------------------------------------------------------------------------- #


def _record_run(config: AppConfig, schedule_id: str, status: str, when: datetime) -> AppConfig:
    updated: list[ScheduleConfig] = []
    for item in config.schedules:
        if item.id == schedule_id:
            item = replace(
                item,
                last_run_at=when.isoformat(timespec="seconds"),
                last_run_status=status,
                # A one-shot rule is finished once it has run.
                enabled=False if item.mode == "once" else item.enabled,
            )
        updated.append(item)
    return replace(config, schedules=tuple(updated))


def save_run_result(schedule_id: str, status: str, when: datetime | None = None) -> None:
    with _CONFIG_LOCK:
        try:
            config = load_config()
        except ValueError:
            logger.warning("无法读取配置，未记录定时任务结果", exc_info=True)
            return
        save_config(_record_run(config, schedule_id, status, when or datetime.now()))


def _resolve(schedule: ScheduleConfig, config: AppConfig):
    device = next((item for item in config.devices if item.id == schedule.device_id), None)
    if device is None:
        raise ValueError("定时任务引用的设备不存在")
    password = None
    if device.auth_method == "password":
        password = credentials.load_password(device.host, device.port, device.username)
        if password is None:
            raise ValueError("该设备没有已保存的密码，无法无人值守执行")
    return device, password


def _window_name(schedule: ScheduleConfig, window_start: datetime) -> str:
    local_path = Path(schedule.source_path).expanduser()
    return resolve_remote_name(
        schedule.remote_name, local_path, today=window_start.date()
    )


def _remote_root(remote_dir: str, resolved_name: str) -> str:
    return posixpath.join(remote_dir.rstrip("/") or "/", resolved_name)


def _cleanup_target(device, password, remote_root: str) -> int:
    known_hosts = hostkeys.known_hosts_path()
    return cleanup_remote_parts(
        host=device.host,
        port=device.port,
        username=device.username,
        remote_root=remote_root,
        auth_method=device.auth_method,
        password=password,
        private_key_path=device.private_key_path or None,
        known_hosts_path=known_hosts if known_hosts.is_file() else None,
    )


def dispatch_schedule(
    manager,
    config: AppConfig,
    schedule: ScheduleConfig,
    *,
    immediate: bool = False,
    now: datetime | None = None,
):
    """Queue a schedule through the normal transfer manager (progress in the UI)."""
    from irecon.api.app import TransferRequest  # local import avoids a cycle

    ensure_source_in_transfer_root(schedule.source_path, config.transfer_root)
    device, password = _resolve(schedule, config)
    target = schedule.remote_dir.strip() or device.remote_dir.strip()
    if not target:
        raise ValueError("该设备与定时任务都没有设置目标目录")
    current = now or datetime.now()
    window_end: datetime | None = None
    cleanup_root: str | None = None
    remote_name = schedule.remote_name or None
    if schedule.time_window:
        if immediate:
            window_start = current
            window_end = current + window_duration(schedule)
        else:
            active = active_window(schedule, current)
            if active is None:
                raise ValueError("当前不在该定时任务的时间段内")
            window_start, window_end = active
        remote_name = _window_name(schedule, window_start)
        cleanup_root = _remote_root(target, remote_name)
    request = TransferRequest(
        host=device.host,
        port=device.port,
        username=device.username,
        remote_dir=target,
        remote_name=remote_name,
        local_path=schedule.source_path,
        auth_method=device.auth_method,
        password=password,
        private_key_path=device.private_key_path or None,
        overwrite=schedule.overwrite,
        recursive=schedule.recursive,
    )
    task = manager.start(request, source="schedule")
    logger.info("定时任务派发 %s → 任务 %s", schedule.name or schedule.id, task.task_id)
    save_run_result(schedule.id, "running", current)
    if schedule.time_window:
        threading.Thread(
            target=_watch_window,
            args=(
                manager,
                task,
                schedule.id,
                window_end,
                cleanup_root,
                device,
                password,
            ),
            daemon=True,
        ).start()
    else:
        threading.Thread(
            target=_watch_result, args=(manager, task, schedule.id), daemon=True
        ).start()
    return task


def _watch_result(manager, task, schedule_id: str) -> None:
    while True:
        time.sleep(2)
        try:
            current = manager.get(task.task_id)
        except Exception:  # noqa: BLE001 - the watcher must not die silently
            return
        if current is None:
            return
        with current.condition:
            status = current.status
        if status in TERMINAL_STATUSES:
            try:
                save_run_result(schedule_id, status)
            except Exception:  # noqa: BLE001
                logger.exception("记录定时任务结果失败")
            return


def _task_remote_root(task) -> str | None:
    request = task.request
    if getattr(request, "target", "sftp") != "sftp":
        return None
    base = (request.remote_dir or "").rstrip("/") or "/"
    if not request.recursive:
        return posixpath.normpath(base)
    name = request.remote_name or Path(request.local_path).name
    return posixpath.normpath(posixpath.join(base, name))


def _remote_paths_overlap(left: str, right: str) -> bool:
    left = posixpath.normpath(left).rstrip("/") or "/"
    right = posixpath.normpath(right).rstrip("/") or "/"
    if left == right:
        return True
    return left.startswith(right.rstrip("/") + "/") or right.startswith(
        left.rstrip("/") + "/"
    )


def _window_target_busy(manager, task_id: str, cleanup_root: str) -> bool:
    lister = getattr(manager, "list_tasks", None)
    if lister is None:
        return False
    for other in lister(500):
        if other.task_id == task_id:
            continue
        with other.condition:
            status = other.status
        if status in TERMINAL_STATUSES:
            continue
        root = _task_remote_root(other)
        if root is not None and _remote_paths_overlap(root, cleanup_root):
            return True
    return False


def _watch_window(
    manager,
    task,
    schedule_id: str,
    end_at: datetime,
    cleanup_root: str,
    device,
    password: str | None,
) -> None:
    """Stop an unfinished time-window task at its deadline, then clean parts."""
    expired = False
    status = "failed"
    while True:
        current = manager.get(task.task_id)
        if current is None:
            return
        with current.condition:
            status = current.status
        if status in TERMINAL_STATUSES:
            break
        if not expired and datetime.now() >= end_at:
            manager.cancel(task.task_id, reason="window_expired")
            expired = True
        time.sleep(0.25)

    cleanup_error: str | None = None
    removed = 0
    if expired:
        if _window_target_busy(manager, task.task_id, cleanup_root):
            cleanup_error = "其他传输正在使用该远端目标文件夹，未清理临时文件"
            logger.warning(
                "跳过时间段清理 %s：%s", cleanup_root, cleanup_error
            )
        else:
            try:
                removed = _cleanup_target(device, password, cleanup_root)
            except Exception as exc:  # noqa: BLE001 - report, never kill silently
                cleanup_error = str(exc)
                logger.warning(
                    "时间段结束清理 %s 的远端临时文件失败：%s", cleanup_root, exc
                )
        try:
            manager.record_window_cleanup(
                task.task_id,
                root=cleanup_root,
                removed=removed,
                error=cleanup_error,
            )
        except Exception:  # noqa: BLE001
            logger.exception("记录时间段清理结果失败")
        if cleanup_error:
            status = "failed"
    try:
        save_run_result(schedule_id, status)
    except Exception:  # noqa: BLE001
        logger.exception("记录时间段任务结果失败")


def run_once(schedule_id: str) -> int:
    """Headless execution used by ``--run-schedule``; returns a process exit code."""
    try:
        config = load_config()
    except ValueError as exc:
        logger.error("定时任务无法读取配置：%s", exc)
        return 2

    schedule = next((item for item in config.schedules if item.id == schedule_id), None)
    if schedule is None:
        logger.error("找不到定时任务 %s", schedule_id)
        return 2

    label = schedule.name or schedule.id
    try:
        ensure_source_in_transfer_root(schedule.source_path, config.transfer_root)
    except ValueError as exc:
        logger.error("定时任务 %s 的来源越界：%s", label, exc)
        save_run_result(schedule_id, "failed")
        return 1
    try:
        device, password = _resolve(schedule, config)
    except (ValueError, credentials.CredentialError) as exc:
        logger.error("定时任务 %s 无法执行：%s", label, exc)
        save_run_result(schedule_id, "failed")
        return 3

    known_hosts = hostkeys.known_hosts_path()
    target = schedule.remote_dir.strip() or device.remote_dir
    remote_name: str | None = schedule.remote_name or None
    cleanup_root: str | None = None
    cancel_event: threading.Event | None = None
    expired = threading.Event()
    timer: threading.Timer | None = None

    if schedule.time_window:
        current = datetime.now()
        active = active_window(schedule, current)
        if active is None:
            logger.warning("定时任务 %s 当前不在时间段内，跳过", label)
            save_run_result(schedule_id, "failed", current)
            if schedule.mode == "once":
                delete_task(schedule.id)
            return 1
        window_start, window_end = active
        remote_name = _window_name(schedule, window_start)
        cleanup_root = _remote_root(target, remote_name)
        cancel_event = threading.Event()

        def expire() -> None:
            expired.set()
            cancel_event.set()

        timer = threading.Timer(
            max(0.0, (window_end - current).total_seconds()), expire
        )
        timer.daemon = True
        timer.start()
        save_run_result(schedule_id, "running", current)

    status = "failed"
    try:
        if schedule.recursive:
            tree = upload_tree(
                host=device.host,
                port=device.port,
                username=device.username,
                local_path=schedule.source_path,
                remote_dir=target,
                remote_name=remote_name,
                auth_method=device.auth_method,
                password=password,
                private_key_path=device.private_key_path or None,
                known_hosts_path=known_hosts if known_hosts.is_file() else None,
                cancel=cancel_event,
                overwrite=schedule.overwrite,
            )
            status = "partial" if tree.failed_count else "succeeded"
        else:
            upload_file(
                host=device.host,
                port=device.port,
                username=device.username,
                local_path=schedule.source_path,
                remote_dir=target,
                auth_method=device.auth_method,
                password=password,
                private_key_path=device.private_key_path or None,
                known_hosts_path=known_hosts if known_hosts.is_file() else None,
                cancel=cancel_event,
                overwrite=schedule.overwrite,
            )
            status = "succeeded"
    except TransferCancelled:
        status = "cancelled"
    except (TransferError, ValueError) as exc:
        logger.error("定时任务 %s 执行失败：%s", label, exc)
        status = "failed"
    except Exception:  # noqa: BLE001 - log and record, never crash silently
        logger.exception("定时任务 %s 执行异常", label)
        status = "failed"
    finally:
        if timer is not None:
            timer.cancel()

    if cleanup_root is not None and expired.is_set():
        try:
            removed = _cleanup_target(device, password, cleanup_root)
            logger.info("时间段结束，已清理 %s 个远端临时文件：%s", removed, cleanup_root)
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "时间段结束清理 %s 的远端临时文件失败：%s", cleanup_root, exc
            )
            status = "failed"

    save_run_result(schedule_id, status)
    if schedule.mode == "once":
        delete_task(schedule.id)
    logger.info("定时任务 %s 执行结束：%s", label, status)
    return 0 if status in ("succeeded", "partial") else 1


class ScheduleLoop(threading.Thread):
    """Fires due schedules while the service is running."""

    def __init__(self, manager, interval: float = TICK_SECONDS) -> None:
        super().__init__(name="irecon-scheduler", daemon=True)
        self._manager = manager
        self._interval = interval
        self._stop = threading.Event()

    def stop(self) -> None:
        self._stop.set()

    def run(self) -> None:
        while not self._stop.wait(self._interval):
            try:
                self.tick()
            except Exception:  # noqa: BLE001 - keep the loop alive
                logger.exception("定时调度线程出错")

    def tick(self, now: datetime | None = None) -> None:
        try:
            config = load_config()
        except ValueError:
            logger.warning("定时调度无法读取配置", exc_info=True)
            return
        current = now or datetime.now()
        for schedule in config.schedules:
            if not schedule.enabled:
                continue
            occurrence = due_at(schedule, current)
            if occurrence is None:
                continue
            if not schedule.time_window and current - occurrence > DUE_GRACE:
                # Too late to fire automatically; the UI offers a manual re-run.
                continue
            try:
                dispatch_schedule(self._manager, config, schedule)
            except (ValueError, credentials.CredentialError) as exc:
                logger.error("定时任务 %s 无法派发：%s", schedule.name or schedule.id, exc)
                save_run_result(schedule.id, "failed", current)


# --------------------------------------------------------------------------- #
# Run lock
# --------------------------------------------------------------------------- #


def run_lock_path() -> Path:
    return app_data_dir() / RUN_LOCK_NAME


class RunLock:
    """Exclusive lock shared by the GUI service and headless scheduled runs."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or run_lock_path()
        self._handle = None

    def acquire(self) -> bool:
        if os.name != "nt":
            return True
        handle = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            handle = open(self.path, "a+b")
            if handle.tell() == 0:
                handle.write(b"L")
                handle.flush()
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            if handle is not None:
                handle.close()
            return False
        self._handle = handle
        return True

    def release(self) -> None:
        if self._handle is None:
            return
        try:
            if os.name == "nt":
                msvcrt.locking(self._handle.fileno(), msvcrt.LK_UNLCK, 1)
        except OSError:
            logger.debug("释放运行锁失败", exc_info=True)
        finally:
            self._handle.close()
            self._handle = None
