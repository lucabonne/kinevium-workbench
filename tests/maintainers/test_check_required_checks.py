"""Offline tests for scripts/check_required_checks.py (P0-04 / E01)."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "check_required_checks", ROOT / "scripts" / "check_required_checks.py"
)
assert _spec and _spec.loader
crc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(crc)


def _ruleset() -> dict:
    return json.loads((ROOT / ".github" / "rulesets" / "main.json").read_text(encoding="utf-8"))


def test_main_ruleset_requires_ci_dco_title_and_security() -> None:
    assert set(crc.required_checks(_ruleset())) == {
        "ci-ok",
        "DCO",
        "Validate PR title",
        "security-ok",
    }


def test_removed_check_is_reported_missing() -> None:
    got = {"DCO": "success", "Validate PR title": "success", "security-ok": "success"}
    assert crc.verdict(crc.required_checks(_ruleset()), got)["ci-ok"] == "MISSING"


def test_failed_secret_scan_blocks() -> None:
    got = {"ci-ok": "success", "DCO": "success", "Validate PR title": "success"}
    got["security-ok"] = "failure"
    result = crc.verdict(crc.required_checks(_ruleset()), got)
    assert [k for k, v in result.items() if v != "success"] == ["security-ok"]
