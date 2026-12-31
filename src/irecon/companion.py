"""Resolve the optional B-side DICOM source for an A-side transfer.

The A and B roots are user settings. A selected path is mapped to the same
relative path under B; when that path does not exist no companion is produced.
The mapping lives here so a future alignment rule only needs to change
:func:`resolve_companion_source`.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from irecon.transfer.naming import validate_remote_name

CompanionKind = Literal["file", "folder"]
RemoteParent = Literal["inside_a", "sibling"]

_INFO_SUFFIX = "_info.json"


@dataclass(frozen=True, slots=True)
class CompanionSource:
    """One B-side path that should produce a DICOM info file."""

    b_path: Path
    kind: CompanionKind
    remote_parent: RemoteParent
    info_name: str
    a_relative: str
    b_relative: str


@dataclass(frozen=True, slots=True)
class CompanionPlan:
    """A generated companion file ready to upload."""

    local_path: Path
    remote_parent: RemoteParent
    remote_name: str


def _resolved(path: str | Path) -> Path:
    return Path(path).expanduser().resolve()


def _info_name(base: str) -> str | None:
    base = base.strip() or "dicom"
    candidate = base[: max(1, 255 - len(_INFO_SUFFIX))] + _INFO_SUFFIX
    try:
        return validate_remote_name(candidate)
    except ValueError:
        return None


def resolve_companion_source(
    a_path: str | Path,
    *,
    recursive: bool,
    a_root: str,
    b_root: str,
    a_remote_name: str | None,
) -> CompanionSource | None:
    """Map an A-side source to its B-side DICOM path, or return ``None``.

    ``None`` is the normal "silently skip" result: roots are unset, A is outside
    A, B has no matching item, or the types do not match.
    """
    if not a_root.strip() or not b_root.strip():
        return None
    try:
        source = _resolved(a_path)
        root_a = _resolved(a_root)
        root_b = _resolved(b_root)
    except OSError:
        return None

    if (
        root_a == root_b
        or root_a.is_relative_to(root_b)
        or root_b.is_relative_to(root_a)
    ):
        return None
    if not source.is_relative_to(root_a):
        return None

    relative = source.relative_to(root_a)
    b_path = root_b if relative == Path(".") else root_b / relative
    try:
        b_path = b_path.resolve()
    except OSError:
        return None
    if not b_path.is_relative_to(root_b):
        return None

    if recursive:
        if not b_path.is_dir():
            return None
        kind: CompanionKind = "folder"
        info_name = _info_name(a_remote_name or source.name)
        remote_parent: RemoteParent = "inside_a"
    else:
        if not b_path.is_file() or b_path.suffix.lower() != ".dcm":
            return None
        kind = "file"
        info_name = _info_name(source.stem)
        remote_parent = "sibling"

    if info_name is None:
        return None

    b_relative = b_path.relative_to(root_b).as_posix()
    return CompanionSource(
        b_path=b_path,
        kind=kind,
        remote_parent=remote_parent,
        info_name=info_name,
        a_relative=relative.as_posix(),
        b_relative=b_relative if b_relative != "." else ".",
    )
