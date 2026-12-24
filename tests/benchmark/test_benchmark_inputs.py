"""P0-15 frozen benchmark inputs and scenario E03 checks."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
from pathlib import Path
from typing import Any

import pytest

from kinevium_core.benchmark import reference_bag as rb
from kinevium_core.benchmark.synthetic_graph import (
    build_reference_graph,
    model_digest,
    project_node_graph,
)
from kinevium_core.fixture_manifest import build_manifest
from kinevium_core.server.synthetic import build_synthetic_model

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[1]
INPUTS = json.loads((HERE / "benchmark_inputs.json").read_text(encoding="utf-8"))
REFERENCE = json.loads((HERE / "reference_benchmarks.json").read_text(encoding="utf-8"))
GRAPH = INPUTS["fixtures"]["synthetic_graph_500_2000"]


def _canon(obj: Any) -> str:
    text = json.dumps(obj, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()


def test_header_and_status() -> None:
    assert INPUTS["schema_version"] == 1
    assert INPUTS["design_revision"] == "v0.13"
    assert INPUTS["status"] == "frozen_inputs_unmeasured"
    assert INPUTS["seed"] == 20261221
    assert REFERENCE["design_revision"] == "v0.13"
    assert REFERENCE["status"] == "target_unmeasured"
    assert all(b["status"] == "target_unmeasured" for b in REFERENCE["benchmarks"])


def test_graph_is_deterministic() -> None:
    assert model_digest(build_reference_graph()) == model_digest(build_reference_graph())
    assert model_digest(build_reference_graph(1)) != model_digest(build_reference_graph(2))


def test_graph_exact_counts_and_digest() -> None:
    model = build_reference_graph(GRAPH["seed"], GRAPH["node_count"], GRAPH["edge_count"])
    nodes, edges = project_node_graph(model)
    assert (len(nodes), len(edges)) == (500, 2000) == (GRAPH["node_count"], GRAPH["edge_count"])
    assert len(set(edges)) == 2000
    assert model.validate_references() == []
    assert model_digest(model) == GRAPH["sha256"]


def test_graph_structure() -> None:
    model = build_reference_graph()
    nodes, edges = project_node_graph(model)
    namespaces = {model.runtime[n].fqn.split("/")[1] for n in nodes}
    assert len(namespaces) >= 5
    touched = {n for p, s, _ in edges for n in (p, s)}
    assert len(nodes) - len(touched) == 5  # isolated nodes
    # At least one feedback cycle (a node reachable from itself).
    succ: dict[str, set[str]] = {}
    for p, s, _ in edges:
        succ.setdefault(p, set()).add(s)

    def reaches(start: str) -> bool:
        seen: set[str] = set()
        stack = list(succ.get(start, ()))
        while stack:
            cur = stack.pop()
            if cur == start:
                return True
            if cur not in seen:
                seen.add(cur)
                stack.extend(succ.get(cur, ()))
        return False

    assert sum(reaches(n) for n in touched) >= 6
    conflicting = [t for t in model.topics.values() if len(t.interface_ids) > 1]
    assert len(conflicting) >= 2
    assert all(
        model.interfaces[i].resolution == "conflicting"
        for t in conflicting
        for i in t.interface_ids
    )
    fan_out = max(sum(1 for _, _, t in edges if t == tid) for tid in model.topics)
    assert fan_out >= 40
    assert all(c.kind == "recorded" for c in model.targets.values())


def test_other_digests_frozen() -> None:
    fixtures = INPUTS["fixtures"]
    assert model_digest(build_synthetic_model()) == fixtures["offline_demo"]["sha256"]
    manifest_path = REPO_ROOT / "examples" / "mixed_robot_ws" / "fixture_manifest.json"
    committed = json.loads(manifest_path.read_text(encoding="utf-8"))
    mixed = fixtures["mixed_robot_ws"]
    assert _canon(committed) == mixed["manifest_sha256"]
    assert committed["seed"] == mixed["seed"]
    assert [f["id"] for f in committed["faults"]] == mixed["expected_fault_ids"]
    fresh = build_manifest(REPO_ROOT / "examples" / "mixed_robot_ws", mixed["seed"])
    assert _canon(fresh) == mixed["manifest_sha256"]


def test_every_fixture_has_a_status() -> None:
    fixtures = INPUTS["fixtures"]
    for fixture_id in REFERENCE["fixtures"]:
        assert fixture_id in fixtures, fixture_id
    for fixture_id in (
        "indexed_reference_session",
        "steady_reference_topic_stream",
        "heavy_preview_stream",
        "multi_domain_sim",
    ):
        entry = fixtures[fixture_id]
        assert entry["status"] == "defined_not_generated"
        assert entry["planned_phase"] and entry["missing"]


def test_metric_definitions_cover_every_benchmark() -> None:
    defs = {m["benchmark_id"]: m for m in INPUTS["metric_definitions"]}
    assert len(defs) == len(INPUTS["metric_definitions"])
    assert set(defs) == {b["id"] for b in REFERENCE["benchmarks"]}
    for bench in REFERENCE["benchmarks"]:
        d = defs[bench["id"]]
        assert d["fixture_id"] == bench["fixture_id"]
        assert d["unit"] == bench["unit"]
        assert d["start"].strip() and d["stop"].strip()
        assert d["fixture_id"] in INPUTS["fixtures"]


def test_ros_environment_and_host_and_repetitions() -> None:
    platforms = {p["id"]: p for p in REFERENCE["reference_platforms"]}
    assert set(INPUTS["ros_environment"]) == set(platforms)
    for pid, env in INPUTS["ros_environment"].items():
        assert env["ROS_DISTRO"] == platforms[pid]["ros_distro"]
        assert env["python_version"] == platforms[pid]["python_version"]
        assert env["RMW_IMPLEMENTATION"] == "rmw_fastrtps_cpp"
        assert env["ROS_DOMAIN_ID"] == "77"
        if env["ROS_DISTRO"] == "humble":
            assert env["ROS_LOCALHOST_ONLY"] == "1"
        else:
            assert env["ROS_AUTOMATIC_DISCOVERY_RANGE"] == "LOCALHOST"
    host = INPUTS["reference_host"]
    assert host["status"] == "first_reference_run_recorded"
    assert host["performance_reference_allowed"] is True
    values = host["values"]
    assert all(values.get(field) for field in host["required_fields"])
    platform = platforms[values["platform_profile_id"]]
    assert values["ros_distro"] == platform["ros_distro"]
    assert values["python_version"].startswith(platform["python_version"] + ".")
    assert platform["os"] in values["os_release"]
    assert len(values["commit_sha"]) == 40
    lat = INPUTS["repetitions"]["interactive_latency"]
    assert (lat["warm_up"], lat["measured_min"]) == (5, 30)
    assert INPUTS["repetitions"]["startup"]["clean_launches"] == 10


_ROSBAGS = importlib.util.find_spec("rosbags") is not None
_CAN_WRITE, _STORAGE = rb.rosbags_can_write() if _ROSBAGS else (False, "rosbags not installed")
needs_rosbags = pytest.mark.skipif(
    not _CAN_WRITE and os.environ.get("KINEVIUM_REQUIRE_ROSBAGS") != "1",
    reason=f"rosbags cannot write bags here: {_STORAGE} (install group 'compat')",
)


def test_bag_definition_frozen() -> None:
    frozen = INPUTS["fixtures"]["reference_bag"]
    assert frozen["definition"] == rb.bag_definition()
    assert frozen["binary_committed"] is False
    assert frozen["definition"]["total_message_count"] == 1650


@needs_rosbags
def test_bag_content_digest_reproducible_and_frozen() -> None:
    first = rb.content_digest()
    assert first == rb.content_digest()
    assert first == INPUTS["fixtures"]["reference_bag"]["content_sha256"]


@needs_rosbags
def test_bag_writes_and_reads_back(tmp_path: Path) -> None:
    from rosbags.highlevel import AnyReader

    out = tmp_path / "bag"
    storage = rb.write_bag(out)
    assert storage == _STORAGE
    with AnyReader([out]) as reader:
        counts = {c.topic: c.msgcount for c in reader.connections}
    assert counts == {t["topic"]: t["message_count"] for t in rb.bag_definition()["topics"]}


def test_harness_quick_produces_valid_record(tmp_path: Path) -> None:
    import run_core_benchmarks as harness

    out = tmp_path / "result.json"
    before = (HERE / "reference_benchmarks.json").read_bytes()
    assert harness.main(["--quick", "--output", str(out)]) == 0
    assert (HERE / "reference_benchmarks.json").read_bytes() == before
    rec = json.loads(out.read_text(encoding="utf-8"))
    assert rec["status"] == "harness_smoke"
    assert rec["requirement_ids"] == ["D27", "D72"]
    assert rec["task_ids"] == ["P0-15"] and rec["scenario_ids"] == ["E03"]
    assert rec["inputs"]["node_count"] == 500 and rec["inputs"]["edge_count"] == 2000
    assert rec["environment"]["python_version"]
    for key in ("build_reference_graph_ms", "snapshot_serialise_json_ms", "apply_delta_ms"):
        stat = rec["metrics"][key]
        assert stat["n"] >= 1 and stat["median"] > 0 and stat["worst"] >= stat["p95"]
    assert rec["metrics"]["snapshot_json_bytes"] > 0
