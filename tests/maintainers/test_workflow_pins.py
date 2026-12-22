"""Every GitHub Action is pinned to a commit, because tags can be moved (T-055)."""

from __future__ import annotations

import re
from pathlib import Path

WORKFLOWS = Path(__file__).resolve().parents[2] / ".github" / "workflows"
_PINNED = re.compile(r"[\w./-]+@[0-9a-f]{40} # v\d+(\.\d+)*")


def test_every_action_is_pinned_to_a_commit_with_its_version() -> None:
    uses = [
        (path.name, match.group(1).strip())
        for path in sorted(WORKFLOWS.glob("*.y*ml"))
        for match in re.finditer(r"^\s*(?:- )?uses:(.*)$", path.read_text("utf-8"), re.MULTILINE)
    ]
    assert uses
    assert [use for use in uses if not _PINNED.fullmatch(use[1])] == []
