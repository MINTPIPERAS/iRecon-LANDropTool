"""Remove unfinished remote partial files below one scheduled target folder."""

from __future__ import annotations

import posixpath
import stat
from pathlib import Path
from typing import Callable

import paramiko

from irecon.transfer.errors import TransferError
from irecon.transfer.remote import (
    classify_connection_error,
    connect_sftp,
    stat_or_none,
    validate_connection,
)

PART_SUFFIX = ".irecon.part"


def _cleanup_tree(
    sftp: paramiko.SFTPClient,
    path: str,
    cancel_check: Callable[[], bool] | None,
) -> int:
    removed = 0
    for item in sftp.listdir_attr(path):
        if cancel_check and cancel_check():
            raise TransferError("清理远端临时文件已取消", code="cancelled")
        name = item.filename
        child = posixpath.join(path, name)
        mode = item.st_mode or 0
        if stat.S_ISDIR(mode):
            removed += _cleanup_tree(sftp, child, cancel_check)
        elif stat.S_ISREG(mode) and name.endswith(PART_SUFFIX):
            sftp.remove(child)
            removed += 1
    return removed


def cleanup_remote_parts(
    *,
    host: str,
    username: str,
    remote_root: str,
    port: int = 22,
    auth_method: str = "key",
    password: str | None = None,
    private_key_path: str | Path | None = None,
    known_hosts_path: str | Path | None = None,
    connect_timeout: float = 15.0,
    cancel_check: Callable[[], bool] | None = None,
    client_factory: Callable[[], paramiko.SSHClient] | None = None,
) -> int:
    """Delete ``*.irecon.part`` below ``remote_root`` and return the count.

    Only regular files in the resolved scheduled folder are considered; final
    files, unrelated directories and everything outside ``remote_root`` are
    left untouched. A missing root means there is nothing to clean.
    """
    validate_connection(
        host=host,
        port=port,
        auth_method=auth_method,
        password=password,
        private_key_path=private_key_path,
        username=username,
    )
    root = posixpath.normpath((remote_root or "").strip())
    if root in {"", ".", "/"}:
        raise ValueError("清理目标目录无效")
    client = None
    try:
        client, sftp = connect_sftp(
            host=host,
            username=username,
            port=port,
            auth_method=auth_method,
            password=password,
            private_key_path=private_key_path,
            known_hosts_path=known_hosts_path,
            connect_timeout=connect_timeout,
            client_factory=client_factory,
        )
        if stat_or_none(sftp, root) is None:
            return 0
        return _cleanup_tree(sftp, root, cancel_check)
    except TransferError:
        raise
    except (OSError, paramiko.SSHException, EOFError) as exc:
        raise classify_connection_error(exc) from exc
    finally:
        if client is not None:
            try:
                client.close()
            except Exception:  # noqa: BLE001 - cleanup must not mask the result
                pass
