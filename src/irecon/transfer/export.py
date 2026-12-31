"""Copy files between two local paths.

The SFTP uploader cannot be reused here: it assumes a remote SSH session and
posix paths. This module keeps the same externally visible behaviour instead:
``.irecon.part`` temporary files, resume by partial length, source-change
checks, overwrite protection, progress callbacks and per-file error isolation.

The same engine serves PC -> USB exports and USB -> PC imports; :class:`CopyContext`
only changes the user-facing wording and which error codes are produced.
"""

from __future__ import annotations

import errno
import logging
import os
import shutil
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from irecon.transfer.errors import TransferCancelled, TransferError
from irecon.transfer.naming import resolve_remote_name
from irecon.transfer.resume import CancelCheck, ProgressCallback, coerce_cancel
from irecon.transfer.scan import DEFAULT_MAX_FILES, scan_directory
from irecon.transfer.tree import FileProgress, TreeFileResult, TreeResult

CHUNK_SIZE = 1024 * 1024
RESERVE_BYTES = 64 * 1024 * 1024
FAT32_MAX_FILE_SIZE = 4 * 1024**3 - 1
_REMOVED_WINERRORS = {2, 3, 21, 55, 1167, 1231}
_REMOVED_ERRNOS = {errno.ENODEV, errno.ENXIO}

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class CopyContext:
    """Wording and error codes for one copy direction.

    Exports keep the historical ``U 盘``/``导出`` vocabulary and ``usb_*`` error
    codes; imports use ``目标文件夹``/``导入`` and ``local_io``.
    """

    target_label: str = "U 盘"
    action_label: str = "导出"
    enforce_fat32: bool = True
    removed_message: str = "U 盘已断开，请重新插入后重试"
    removed_code: str = "usb_removed"
    io_code: str = "usb_io"


USB_EXPORT = CopyContext()
LOCAL_IMPORT = CopyContext(
    target_label="目标文件夹",
    action_label="导入",
    enforce_fat32=False,
    removed_message="目标磁盘不可用，请检查磁盘是否已断开",
    removed_code="destination_missing",
    io_code="local_io",
)


@dataclass(frozen=True, slots=True)
class ExportResult:
    local_path: Path
    target_path: str
    size: int
    resumed_from: int


def _format_size(value: int) -> str:
    units = ("B", "KB", "MB", "GB", "TB")
    amount = float(max(0, value))
    for unit in units:
        if amount < 1024 or unit == units[-1]:
            if amount >= 100 or unit == "B":
                return f"{amount:.0f} {unit}"
            return f"{amount:.1f} {unit}"
        amount /= 1024
    return f"{amount:.1f} TB"


def _check_cancel(check: CancelCheck, context: CopyContext = USB_EXPORT) -> None:
    if check():
        raise TransferCancelled(
            f"{context.action_label}已取消，已保留{context.target_label}临时文件"
        )


def _source_signature(path: Path) -> tuple[int, int]:
    stats = path.stat()
    return stats.st_size, stats.st_mtime_ns


def _is_removed(exc: OSError) -> bool:
    winerror = getattr(exc, "winerror", None)
    return winerror in _REMOVED_WINERRORS or exc.errno in _REMOVED_ERRNOS


def _write_error(exc: OSError, context: CopyContext = USB_EXPORT) -> TransferError:
    if _is_removed(exc):
        return TransferError(context.removed_message, code=context.removed_code)
    if exc.errno == errno.ENOSPC:
        return TransferError("目标位置空间不足", code="insufficient_space")
    if isinstance(exc, PermissionError):
        return TransferError(
            f"无法写入{context.target_label}，请检查是否只读或被其他程序占用",
            code=context.io_code,
        )
    return TransferError(
        f"写入{context.target_label}失败：{exc.strerror or exc}", code=context.io_code
    )


def _ensure_space(
    destination: Path, needed: int, context: CopyContext = USB_EXPORT
) -> None:
    if needed <= 0:
        return
    try:
        free = shutil.disk_usage(destination).free
    except OSError as exc:
        raise _write_error(exc, context) from exc
    if free < needed + RESERVE_BYTES:
        raise TransferError(
            f"{context.target_label}空间不足："
            f"还需要 {_format_size(needed)}，当前可用 {_format_size(free)}"
            f"（预留 {_format_size(RESERVE_BYTES)}）",
            code="insufficient_space",
        )


def _check_fat32(
    size: int, filesystem: str | None, context: CopyContext = USB_EXPORT
) -> None:
    if not context.enforce_fat32:
        return
    if (filesystem or "").upper() == "FAT32" and size > FAT32_MAX_FILE_SIZE:
        raise TransferError(
            "U 盘是 FAT32 格式，单个文件不能超过 4 GB；"
            "请改用 exFAT/NTFS 或拆分文件",
            code="file_too_large",
        )


def copy_one(
    source_path: str | Path,
    destination_dir: str | Path,
    *,
    progress: ProgressCallback | None = None,
    cancel: CancelCheck | threading.Event | None = None,
    overwrite: bool = False,
    filesystem: str | None = None,
    context: CopyContext = USB_EXPORT,
) -> ExportResult:
    """Copy one file into an existing directory, resuming its ``.part`` file."""
    check = coerce_cancel(cancel)
    source = Path(source_path).expanduser()
    destination = Path(destination_dir).expanduser()
    if not source.is_file():
        raise ValueError("选择的本地文件不存在或不是普通文件")
    if not destination.is_dir():
        raise ValueError(f"{context.target_label}未连接或目标文件夹不存在")

    final_path = destination / source.name
    partial_path = final_path.with_name(final_path.name + ".irecon.part")
    initial_signature = _source_signature(source)
    total = initial_signature[0]

    _check_cancel(check, context)
    if os.path.normcase(os.path.abspath(source)) == os.path.normcase(
        os.path.abspath(final_path)
    ):
        raise TransferError(
            f"源文件已经在{context.target_label}的这个位置，"
            f"无需重复{context.action_label}",
            code="same_file",
        )
    if final_path.exists() and not overwrite:
        raise TransferError(f"{context.target_label}上已有同名文件", code="target_exists")

    try:
        offset = partial_path.stat().st_size if partial_path.is_file() else 0
    except OSError as exc:
        raise _write_error(exc, context) from exc
    if offset > total:
        raise TransferError(
            f"{context.target_label}上的临时文件大于源文件，"
            "状态冲突；未自动覆盖或截断",
            code="state_conflict",
        )
    _check_fat32(total, filesystem, context)
    _ensure_space(destination, total - offset, context)

    if offset == total:
        if not partial_path.exists():
            try:
                partial_path.touch()
            except OSError as exc:
                raise _write_error(exc, context) from exc
    else:
        started = time.monotonic()
        try:
            with source.open("rb") as source_file, partial_path.open("ab") as partial:
                source_file.seek(offset)
                sent = offset
                if progress:
                    progress(sent, total)
                while chunk := source_file.read(CHUNK_SIZE):
                    _check_cancel(check, context)
                    partial.write(chunk)
                    sent += len(chunk)
                    if progress:
                        progress(sent, total)
                partial.flush()
                # Without fsync a later safe-eject would still flush, but an
                # abrupt unplug would lose the buffered tail.
                os.fsync(partial.fileno())
        except OSError as exc:
            raise _write_error(exc, context) from exc
        elapsed = time.monotonic() - started
        if elapsed > 5:
            logger.info(
                "%s %s：%s 字节，耗时 %.1fs",
                context.action_label,
                source.name,
                total,
                elapsed,
            )

    _check_cancel(check, context)
    try:
        current_signature = _source_signature(source)
    except OSError as exc:
        raise TransferError(
            f"源文件在{context.action_label}期间被移动或删除；已保留临时文件",
            code="local_changed",
        ) from exc
    if current_signature != initial_signature:
        raise TransferError(
            f"源文件在{context.action_label}期间发生变化；已保留临时文件",
            code="local_changed",
        )
    try:
        written = partial_path.stat().st_size
    except OSError as exc:
        raise _write_error(exc, context) from exc
    if written != total:
        raise TransferError(
            f"{context.target_label}临时文件长度不匹配："
            f"期望 {total} 字节，实际 {written} 字节",
            code="verify_failed",
        )

    try:
        if overwrite:
            os.replace(partial_path, final_path)
        else:
            if final_path.exists():
                raise TransferError(
                    f"{context.target_label}上已有同名文件", code="target_exists"
                )
            os.rename(partial_path, final_path)
    except TransferError:
        raise
    except FileExistsError as exc:
        raise TransferError(
            f"{context.target_label}上已有同名文件", code="target_exists"
        ) from exc
    except OSError as exc:
        raise TransferError(
            "文件已复制完成，但保存到最终位置时失败；临时文件已保留",
            code="publish_failed",
        ) from exc

    try:
        stats = source.stat()
        os.utime(final_path, ns=(stats.st_atime_ns, stats.st_mtime_ns))
    except OSError:
        pass
    if progress:
        progress(total, total)
    return ExportResult(source, str(final_path), total, offset)


def export_file(
    *,
    local_path: str | Path,
    destination_root: str | Path,
    filesystem: str | None = None,
    progress: ProgressCallback | None = None,
    cancel: CancelCheck | threading.Event | None = None,
    overwrite: bool = False,
    context: CopyContext = USB_EXPORT,
) -> ExportResult:
    """Export one file to the root of a destination (the selected USB drive)."""
    root = Path(destination_root).expanduser()
    if not root.is_dir():
        raise ValueError(f"{context.target_label}未连接或目标目录不存在")
    return copy_one(
        local_path,
        root,
        progress=progress,
        cancel=cancel,
        overwrite=overwrite,
        filesystem=filesystem,
        context=context,
    )


def export_tree(
    *,
    local_path: str | Path,
    destination_root: str | Path,
    remote_name: str | None = None,
    filesystem: str | None = None,
    progress: ProgressCallback | None = None,
    file_progress: FileProgress | None = None,
    cancel: CancelCheck | threading.Event | None = None,
    overwrite: bool = False,
    max_files: int = DEFAULT_MAX_FILES,
    context: CopyContext = USB_EXPORT,
) -> TreeResult:
    """Export a folder into ``destination_root/<remote_name>``.

    The selected folder becomes one subdirectory, matching the SFTP tree
    behaviour. Empty directories are recreated. A failing file is recorded and
    the batch continues, but a disconnected drive or a full disk aborts the
    whole task because every later file would fail the same way.
    """
    check = coerce_cancel(cancel)
    source_root = Path(local_path).expanduser()
    if not source_root.is_dir():
        raise ValueError("本地文件夹不存在或不是目录")
    root = Path(destination_root).expanduser()
    if not root.is_dir():
        raise ValueError(f"{context.target_label}未连接或目标目录不存在")

    scan = scan_directory(source_root, max_files=max_files)
    resolved_name = resolve_remote_name(remote_name, source_root)
    target_root = root / resolved_name
    total = scan.total_size
    files_total = scan.total_files

    if os.path.normcase(os.path.abspath(source_root)) == os.path.normcase(
        os.path.abspath(target_root)
    ):
        raise TransferError(
            f"源文件夹已经在{context.target_label}的这个位置，"
            f"无需重复{context.action_label}",
            code="same_file",
        )

    _ensure_space(root, total, context)
    try:
        target_root.mkdir(parents=True, exist_ok=True)
    except FileExistsError as exc:
        raise TransferError(
            f"{context.target_label}上已有同名文件，无法创建文件夹",
            code="target_exists",
        ) from exc
    except OSError as exc:
        raise _write_error(exc, context) from exc

    results: list[TreeFileResult] = []
    skipped = list(scan.skipped)
    highest = 0
    ok_count = 0
    sent_base = 0

    for rel_dir in scan.empty_dirs:
        try:
            target_root.joinpath(*rel_dir.split("/")).mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            skipped.append({"path": rel_dir, "reason": f"无法创建目录: {exc}"})

    for index, item in enumerate(scan.files, start=1):
        if check():
            raise TransferCancelled(
                f"{context.action_label}已取消，已保留{context.target_label}临时文件"
            )
        target_dir = (
            target_root.joinpath(*item.rel_dir.split("/"))
            if item.rel_dir
            else target_root
        )
        try:
            target_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            results.append(
                TreeFileResult(
                    rel_path=item.rel_path,
                    remote_path=str(target_dir / item.path.name),
                    size=item.size,
                    ok=False,
                    error=str(exc),
                    error_code="usb_io",
                )
            )
            continue
        if file_progress:
            file_progress(item.rel_path, index, files_total)

        def report(sent_in_file: int, _file_total: int, base: int = sent_base) -> None:
            nonlocal highest
            value = base + sent_in_file
            if value > highest:
                highest = value
            if progress:
                progress(highest, total)

        try:
            exported = copy_one(
                item.path,
                target_dir,
                progress=report,
                cancel=check,
                overwrite=overwrite,
                filesystem=filesystem,
                context=context,
            )
            ok_count += 1
            sent_base += item.size
            results.append(
                TreeFileResult(
                    rel_path=item.rel_path,
                    remote_path=exported.target_path,
                    size=item.size,
                    ok=True,
                )
            )
        except TransferCancelled:
            raise
        except TransferError as exc:
            if exc.code in {context.removed_code, "insufficient_space"}:
                raise
            results.append(
                TreeFileResult(
                    rel_path=item.rel_path,
                    remote_path=str(target_dir / item.path.name),
                    size=item.size,
                    ok=False,
                    error=str(exc),
                    error_code=exc.code,
                )
            )
        except ValueError as exc:
            results.append(
                TreeFileResult(
                    rel_path=item.rel_path,
                    remote_path=str(target_dir / item.path.name),
                    size=item.size,
                    ok=False,
                    error=str(exc),
                    error_code="local_changed",
                )
            )
        except OSError as exc:
            mapped = _write_error(exc, context)
            if mapped.code in {context.removed_code, "insufficient_space"}:
                raise mapped from exc
            results.append(
                TreeFileResult(
                    rel_path=item.rel_path,
                    remote_path=str(target_dir / item.path.name),
                    size=item.size,
                    ok=False,
                    error=str(mapped),
                    error_code=mapped.code,
                )
            )
        if file_progress:
            file_progress(item.rel_path, index, files_total)

    return TreeResult(
        local_root=scan.root,
        remote_root=str(target_root),
        files=tuple(results),
        ok_count=ok_count,
        failed_count=len(results) - ok_count,
        skipped=tuple(skipped),
        size=total,
    )
