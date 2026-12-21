"""Seeded manifest reproducibility and drift checks (P0-03, E03, §17.2)."""

from __future__ import annotations

import json
from pathlib import Path

from kinevium_core.fixture_manifest import (
    DEFAULT_SEED,
    MANIFEST_FILENAME,
    build_manifest,
    generate,
    main,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
FIXTURE_ROOT = REPO_ROOT / "examples" / "mixed_robot_ws"
COMMITTED = FIXTURE_ROOT / MANIFEST_FILENAME

REQUIRED_FAULT_CHECKS = {
    "wrong QoS": "QOS_INCOMPATIBLE",
    "wrong type": "TYPE_MISMATCH",
    "remap mismatch": "DECLARED_NOT_LIVE",
    "process exit / missing node": "MISSING_NODE",
    "orphan TF": "TF_ORPHAN",
    "duplicate names": "DUPLICATE_NODE_NAME",
}


def test_same_seed_is_byte_identical() -> None:
    assert generate(FIXTURE_ROOT, DEFAULT_SEED) == generate(FIXTURE_ROOT, DEFAULT_SEED)


def test_different_seed_changes_seeded_fields_only() -> None:
    a = build_manifest(FIXTURE_ROOT, 1)
    b = build_manifest(FIXTURE_ROOT, 2)
    assert a["manifest_id"] != b["manifest_id"]
    assert a["sources"] == b["sources"]
    assert a["expected_graph"] == b["expected_graph"]


def test_committed_manifest_matches_fresh_output() -> None:
    assert COMMITTED.read_text(encoding="utf-8") == generate(FIXTURE_ROOT, DEFAULT_SEED), (
        "fixture_manifest.json drifted; regenerate with "
        "`python -m kinevium_core.fixture_manifest --output "
        "examples/mixed_robot_ws/fixture_manifest.json`"
    )


def test_cli_check_mode(tmp_path: Path) -> None:
    out = tmp_path / "m.json"
    assert main(["--fixture-root", str(FIXTURE_ROOT), "--output", str(out)]) == 0
    assert main(["--fixture-root", str(FIXTURE_ROOT), "--output", str(out), "--check"]) == 0
    out.write_text("{}\n", encoding="utf-8")
    assert main(["--fixture-root", str(FIXTURE_ROOT), "--output", str(out), "--check"]) == 1


def test_manifest_has_no_run_local_values() -> None:
    text = COMMITTED.read_text(encoding="utf-8")
    assert str(REPO_ROOT) not in text
    assert "recorded_at" not in text
    assert "pid" not in json.loads(text)


def test_every_fault_class_present() -> None:
    manifest = json.loads(COMMITTED.read_text(encoding="utf-8"))
    faults = {f["id"]: f for f in manifest["faults"]}
    assert len(faults) == 7
    all_checks = {c for f in faults.values() for c in f["expected_checks"]}
    for label, code in REQUIRED_FAULT_CHECKS.items():
        assert code in all_checks, label
    multi = faults["multi_domain_same_fqn"]
    assert multi["expect_no_warning"] is True
    assert multi["subjects"]["domains"] == [11, 12]
    for fault in faults.values():
        assert fault["reproduction_command"]
        assert len(fault["scenario_id"]) == 12


def test_launch_include_tree_covers_nested_cross_format() -> None:
    manifest = json.loads(COMMITTED.read_text(encoding="utf-8"))
    launch = manifest["launch"]
    formats = {f["format"] for f in launch["files"]}
    assert formats == {"python", "xml", "yaml"}
    assert launch["entry_points"] == ["src/mixed_robot_bringup/launch/faults_scenario.launch.py"]
    root = launch["include_tree"]["roots"][0]
    assert [c["path"] for c in root["includes"]] == [
        "src/mixed_robot_bringup/launch/robot.launch.py"
    ]
    nested = {c["path"] for c in root["includes"][0]["includes"]}
    assert nested == {
        "src/mixed_robot_bringup/launch/control.launch.yaml",
        "src/mixed_robot_bringup/launch/perception.launch.xml",
    }
    by_path = {f["path"]: f for f in launch["files"]}
    robot = by_path["src/mixed_robot_bringup/launch/robot.launch.py"]
    assert len(robot["cross_format_includes"]) == 2
    faults_scn = by_path["src/mixed_robot_bringup/launch/faults_scenario.launch.py"]
    assert faults_scn["ros_domain_ids"] == [11, 12]


def test_expected_graph_and_packages() -> None:
    manifest = json.loads(COMMITTED.read_text(encoding="utf-8"))
    names = [p["name"] for p in manifest["packages"]]
    assert names == sorted(names)
    assert set(names) == {
        "mixed_robot_bringup",
        "mixed_robot_cpp",
        "mixed_robot_interfaces",
        "mixed_robot_py",
    }
    fqns = {n["fqn"] for n in manifest["expected_graph"]["nodes"]}
    assert {"/camera_publisher", "/driver_node", "/motor_lifecycle_node"} <= fqns
    assert all(len(s["sha256"]) == 64 for s in manifest["sources"])
