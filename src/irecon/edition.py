"""Build-edition switch for features that only ship in the lab build.

The standard build is the default and keeps the optional USB import and local
cleanup endpoints unreachable. The lab branch flips :data:`DEFAULT_EDITION` to
``"lab"``; ``IRECON_EDITION`` can override it per process for tests and local
development.
"""

from __future__ import annotations

import os

STANDARD = "standard"
LAB = "lab"
DEFAULT_EDITION = STANDARD

_VALID_EDITIONS = {STANDARD, LAB}


def current_edition() -> str:
    """Return the active edition, falling back to the build default."""
    value = os.environ.get("IRECON_EDITION", "").strip().lower()
    return value if value in _VALID_EDITIONS else DEFAULT_EDITION


def is_lab() -> bool:
    """Whether the lab-only feature set is enabled."""
    return current_edition() == LAB
