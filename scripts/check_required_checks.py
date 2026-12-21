#!/usr/bin/env python3
"""Compare a ruleset's required status checks with what each open PR reported.

Used for P0-04 / scenario E01 (design §19.1, §22): it names any required check that
is missing or not successful on a PR head, so a removed or renamed check is visible
even before the ruleset is applied. Needs an authenticated ``gh`` CLI.

    python3 scripts/check_required_checks.py OWNER/REPO [.github/rulesets/main.json] [PR ...]

Exit code: 0 when every listed PR has all required checks green, 1 when at least one
PR is blocked, 3 while checks are still running.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

PENDING = {"queued", "in_progress", "pending", "waiting", "requested"}


def required_checks(ruleset: dict[str, Any]) -> list[str]:
    return [
        check["context"]
        for rule in ruleset.get("rules", [])
        if rule.get("type") == "required_status_checks"
        for check in rule["parameters"]["required_status_checks"]
    ]


def _gh(path: str) -> Any:
    # Fixed argument list, no shell; path is built from the repo name and API ids.
    out = subprocess.check_output(["gh", "api", path], text=True)  # noqa: S603,S607
    return json.loads(out)


def reported_checks(repo: str, sha: str) -> dict[str, str]:
    runs = _gh(f"repos/{repo}/commits/{sha}/check-runs?per_page=100")["check_runs"]
    got = {run["name"]: run["conclusion"] or run["status"] for run in runs}
    for status in _gh(f"repos/{repo}/commits/{sha}/status")["statuses"]:
        got.setdefault(status["context"], status["state"])
    return got


def verdict(required: list[str], got: dict[str, str]) -> dict[str, str]:
    return {name: got.get(name, "MISSING") for name in required}


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__, file=sys.stderr)
        return 2
    repo = argv[1]
    ruleset_path = Path(argv[2]) if len(argv) > 2 else Path(".github/rulesets/main.json")
    required = required_checks(json.loads(ruleset_path.read_text(encoding="utf-8")))
    wanted = {int(n) for n in argv[3:]}
    pulls = _gh(f"repos/{repo}/pulls?state=open&per_page=100")
    blocked = pending = False
    for pr in sorted(pulls, key=lambda p: p["number"]):
        if wanted and pr["number"] not in wanted:
            continue
        sha = pr["head"]["sha"]
        got = reported_checks(repo, sha)
        result = verdict(required, got)
        pending |= any(state in PENDING for state in result.values())
        bad = [f"{name}={state}" for name, state in result.items() if state != "success"]
        blocked |= bool(bad)
        print(f"PR #{pr['number']} {sha[:7]} {pr['title']!r}")
        print(f"  required: {result}")
        print("  => " + ("all required checks green" if not bad else "BLOCKED: " + ", ".join(bad)))
    if pending:
        return 3
    return 1 if blocked else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
