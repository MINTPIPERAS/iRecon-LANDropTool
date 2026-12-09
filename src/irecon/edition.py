"""Build-edition switch for features that only ship in the lab build.

The standard build is the default and keeps the optional USB import and local
cleanup endpoints unreachable. ``IRECON_EDITION`` overrides the edition for
development and tests. A packaged sidecar reads ``edition.txt`` next to
``sys.executable`` instead, so an inherited environment variable cannot
accidentally unlock lab-only endpoints in a standard install.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

STANDARD = "standard"
LAB = "lab"
DEFAULT_EDITION = STANDARD
EDITION_MARKER_NAME = "edition.txt"

_VALID_EDITIONS = {STANDARD, LAB}


def _marker_edition() -> str | None:
    """Read the build-time marker beside the frozen sidecar executable."""
    marker = Path(sys.executable).resolve().with_name(EDITION_MARKER_NAME)
    try:
        value = marker.read_text(encoding="utf-8").strip().lower()
    except OSError:
        return None
    return value if value in _VALID_EDITIONS else None


def current_edition() -> str:
    """Return the active edition.

    Frozen builds are driven by the bundled marker and fail closed to
    ``standard`` if it is missing or invalid. Source runs keep using the
    environment variable and the build default.
    """
    if getattr(sys, "frozen", False):
        return _marker_edition() or STANDARD

    value = os.environ.get("IRECON_EDITION", "").strip().lower()
    return value if value in _VALID_EDITIONS else DEFAULT_EDITION


def is_lab() -> bool:
    """Whether the lab-only feature set is enabled."""
    return current_edition() == LAB
