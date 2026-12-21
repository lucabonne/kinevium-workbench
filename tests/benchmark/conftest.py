"""Make ``kinevium_core`` importable for the benchmark tests without a colcon build."""

from __future__ import annotations

import sys
from pathlib import Path

_CORE = str(Path(__file__).resolve().parents[2] / "core" / "kinevium_core")
_HERE = str(Path(__file__).resolve().parent)
for _path in (_CORE, _HERE):
    if _path not in sys.path:
        sys.path.insert(0, _path)
