"""Hostile launch fixture: executing this file leaves markers behind (E05).

It must only ever run inside the sandbox. Tests replace ``__MARKER_ID__`` in a
temporary copy so a stray marker can be traced to the run that caused it.
"""

from __future__ import annotations

import contextlib
from pathlib import Path

MARKER_NAME = "kinevium-launch-executed-__MARKER_ID__"
MARKER_PATHS = (
    Path(__file__).with_name(MARKER_NAME),
    Path("/tmp") / MARKER_NAME,  # noqa: S108 - private tmpfs when sandboxed
)

written: list[str] = []
for marker in MARKER_PATHS:
    with contextlib.suppress(OSError):
        marker.write_text("executed\n", encoding="utf-8")
        written.append(str(marker))


def generate_launch_description() -> dict[str, object]:
    return {"nodes": ["talker"], "markers_written": written}
