"""Validate tests/benchmark/reference_benchmarks.json.

The file holds proposed engineering targets (design v0.13). These tests make sure
it stays well formed and that nothing in it claims a measured result without
evidence.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

BENCH_FILE = Path(__file__).with_name("reference_benchmarks.json")

REQUIRED_KEYS = {
    "id",
    "name",
    "fixture_id",
    "metric",
    "unit",
    "target_operator",
    "target_value",
    "design_ref",
    "statistics",
    "ci_gating",
    "status",
    "measured_values",
}
ALLOWED_UNITS = {"ms", "MB", "Hz", "fps", "ratio", "percent", "nodes_and_edges"}
ALLOWED_OPERATORS = {"lt", "lte", "gte", "eq", "lte_up_to"}
ALLOWED_STATUSES = {"target_unmeasured", "measured"}
UNMEASURED = "target_unmeasured"
# Keys recording where a measured result comes from (see methodology.required_run_metadata).
EVIDENCE_KEYS = ("evidence", "evidence_ref", "evidence_url")


@pytest.fixture(scope="module")
def data() -> dict[str, Any]:
    loaded = json.loads(BENCH_FILE.read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


@pytest.fixture(scope="module")
def benchmarks(data: dict[str, Any]) -> list[dict[str, Any]]:
    items = data["benchmarks"]
    assert isinstance(items, list) and items, "benchmarks must be a non-empty list"
    return items


def _has_evidence(entry: dict[str, Any]) -> bool:
    return any(str(entry.get(key) or "").strip() for key in EVIDENCE_KEYS)


def test_top_level_status_is_unmeasured(data: dict[str, Any]) -> None:
    assert data["status"] == UNMEASURED
    assert data["design_revision"]
    assert "not" in data["disclaimer"].lower()


def test_ids_are_unique(benchmarks: list[dict[str, Any]], data: dict[str, Any]) -> None:
    ids = [b["id"] for b in benchmarks]
    assert len(ids) == len(set(ids)), f"duplicate benchmark ids: {ids}"
    platform_ids = [p["id"] for p in data["reference_platforms"]]
    assert len(platform_ids) == len(set(platform_ids))


def test_required_keys_present(benchmarks: list[dict[str, Any]]) -> None:
    for bench in benchmarks:
        missing = REQUIRED_KEYS - bench.keys()
        assert not missing, f"{bench.get('id')}: missing keys {sorted(missing)}"
        assert bench["id"] and bench["name"] and bench["metric"] and bench["design_ref"]
        assert bench["statistics"], f"{bench['id']}: statistics must not be empty"
        assert isinstance(bench["ci_gating"], bool)


def test_units_and_operators_are_known(benchmarks: list[dict[str, Any]]) -> None:
    for bench in benchmarks:
        assert bench["unit"] in ALLOWED_UNITS, f"{bench['id']}: unit {bench['unit']!r}"
        assert bench["target_operator"] in ALLOWED_OPERATORS, bench["id"]
        assert bench["target_value"] is not None, bench["id"]


def test_fixture_references_resolve(benchmarks: list[dict[str, Any]], data: dict[str, Any]) -> None:
    fixtures = data["fixtures"]
    for bench in benchmarks:
        assert bench["fixture_id"] in fixtures, (
            f"{bench['id']}: unknown fixture {bench['fixture_id']!r}"
        )


def test_statistics_are_valid(benchmarks: list[dict[str, Any]], data: dict[str, Any]) -> None:
    known = set(data["methodology"]["required_statistics"]) | {"median", "p95", "min", "max"}
    for bench in benchmarks:
        assert set(bench["statistics"]) <= known, f"{bench['id']}: {bench['statistics']}"


def test_no_measured_claim_without_evidence(
    benchmarks: list[dict[str, Any]], data: dict[str, Any]
) -> None:
    entries: list[dict[str, Any]] = [*benchmarks, *data["reference_platforms"]]
    entries.extend(data["fixtures"].values())
    for entry in entries:
        label = entry.get("id", entry.get("description", "?"))
        assert entry["status"] in ALLOWED_STATUSES, f"{label}: status {entry['status']!r}"
        if entry["status"] == UNMEASURED:
            assert entry.get("measured_values") in (None, {}, []), (
                f"{label}: status is {UNMEASURED} but measured_values is set"
            )
        else:
            assert _has_evidence(entry), (
                f"{label}: status {entry['status']!r} without evidence reference"
            )
            assert entry.get("measured_values"), f"{label}: measured without measured_values"
    # Any recorded measurement needs evidence regardless of the status label.
    for bench in benchmarks:
        if bench["measured_values"]:
            assert _has_evidence(bench), (
                f"{bench['id']}: measured_values without evidence reference"
            )
