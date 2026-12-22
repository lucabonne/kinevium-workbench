"""Verdict logic of scripts/observe_fixture.py on recorded-style CLI text (P0-03, no ROS)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "observe_fixture", ROOT / "scripts" / "observe_fixture.py"
)
assert _spec and _spec.loader
of = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = of  # dataclasses look the module up while it executes
_spec.loader.exec_module(of)

EXPECTED = yaml.safe_load(of.DEFAULT_EXPECTED.read_text(encoding="utf-8"))

NODES_EARLY = """\
WARNING: Be aware that there are nodes in the graph that share an exact name, which can have \
unintended side effects.
/camera_publisher
/driver_node
/driver_node
/fault_type_mismatch
/filter_component
/launch_ros_4242
/motor_lifecycle_node
/object_detector
/orphan_static_tf
/perception_container
/transient_node
"""
NODES_LATE = NODES_EARLY.replace("/transient_node\n", "")

TOPICS = """\
/camera/frame [mixed_robot_interfaces/msg/SensorFrame]
/detections [mixed_robot_interfaces/msg/DetectionArray]
/detections/filtered [mixed_robot_interfaces/msg/DetectionArray]
/detections_remapped_away [mixed_robot_interfaces/msg/DetectionArray]
/diagnostics_bus [std_msgs/msg/Int32, std_msgs/msg/String]
/motor/cmd_status [std_msgs/msg/String]
/parameter_events [rcl_interfaces/msg/ParameterEvent]
/rosout [rcl_interfaces/msg/Log]
/tf_static [tf2_msgs/msg/TFMessage]
"""


def _endpoint(node: str, kind: str, msg_type: str, reliability: str, jazzy: bool) -> str:
    type_hash = "Topic type hash: RIHS01_0123abcd\n" if jazzy else ""
    return (
        f"Node name: {node}\nNode namespace: /\nTopic type: {msg_type}\n{type_hash}"
        f"Endpoint type: {kind}\nGID: 01.0f.ba.ec.00.00.00.00\nQoS profile:\n"
        f"  Reliability: {reliability}\n  History (Depth): UNKNOWN\n  Durability: VOLATILE\n"
        "  Lifespan: Infinite\n  Deadline: Infinite\n  Liveliness: AUTOMATIC\n"
        "  Liveliness lease duration: Infinite\n\n"
    )


def _info(
    types: str,
    pubs: list[tuple[str, str, str]],
    subs: list[tuple[str, str, str]],
    jazzy: bool = False,
) -> str:
    out = f"Type: {types}\n\nPublisher count: {len(pubs)}\n\n"
    out += "".join(_endpoint(n, "PUBLISHER", t, r, jazzy) for n, t, r in pubs)
    out += f"Subscription count: {len(subs)}\n\n"
    return out + "".join(_endpoint(n, "SUBSCRIPTION", t, r, jazzy) for n, t, r in subs)


FRAME = "mixed_robot_interfaces/msg/SensorFrame"
ARRAY = "mixed_robot_interfaces/msg/DetectionArray"
STRING, INT32 = "std_msgs/msg/String", "std_msgs/msg/Int32"

TF = """\
transforms:
- header:
    stamp:
      sec: 1798000000
      nanosec: 12
    frame_id: orphan_root
  child_frame_id: orphan_lidar_link
  transform:
    translation:
      x: 0.0
      y: 0.0
      z: 0.0
    rotation:
      x: 0.0
      y: 0.0
      z: 0.0
      w: 1.0
---
"""

DIED = (
    "[ERROR] [fault_injector-6]: process has died [pid 2211, exit code 1, cmd "
    "'/ws/install_examples/mixed_robot_py/lib/mixed_robot_py/fault_injector --ros-args "
    "-r __node:=transient_node -r __ns:=/ --params-file /tmp/launch_params_x']."
)


def _observations(jazzy: bool = False) -> Any:
    return of.Observations(
        nodes_early=NODES_EARLY,
        nodes_late=NODES_LATE,
        topics=TOPICS,
        topic_info={
            "/camera/frame": _info(
                FRAME,
                [("camera_publisher", FRAME, "BEST_EFFORT")],
                [("object_detector", FRAME, "RELIABLE")],
                jazzy,
            ),
            "/diagnostics_bus": _info(
                f"['{INT32}', '{STRING}']",
                [
                    ("fault_type_mismatch", INT32, "RELIABLE"),
                    ("driver_node", STRING, "RELIABLE"),
                ],
                [],
                jazzy,
            ),
            "/detections": _info(ARRAY, [], [("driver_node", ARRAY, "RELIABLE")], jazzy),
            "/detections_remapped_away": _info(
                ARRAY, [("object_detector", ARRAY, "RELIABLE")], [], jazzy
            ),
        },
        tf=TF,
        launch_log=[(1.0, "[INFO] [launch]: started"), (31.6, DIED)],
        domain_nodes={11: "/camera_publisher\n", 12: "/camera_publisher\n"},
    )


@pytest.mark.parametrize("jazzy", [False, True])
def test_all_declared_faults_observed(jazzy: bool) -> None:
    report = of.evaluate(EXPECTED, _observations(jazzy))
    assert report["failed_faults"] == []
    assert {v["observed"] for v in report["faults"].values()} == {True}
    assert set(report["faults"]) == {f["id"] for f in EXPECTED["faults"]} == set(of.CHECKS)
    assert report["ok"], report


def _break(fault_id: str, obs: Any) -> None:
    if fault_id == "qos_incompatible":
        obs.topic_info["/camera/frame"] = obs.topic_info["/camera/frame"].replace(
            "BEST_EFFORT", "RELIABLE"
        )
    elif fault_id == "type_mismatch":
        obs.topics = obs.topics.replace(f"{INT32}, ", "")
    elif fault_id == "declared_not_live":
        obs.topic_info["/detections"] = _info(ARRAY, [("object_detector", ARRAY, "RELIABLE")], [])
    elif fault_id == "node_exit_after_30s":
        obs.launch_log = []
    elif fault_id == "tf_orphan":
        obs.tf += TF.replace("orphan_root", "base_link").replace("orphan_lidar_link", "orphan_root")
    elif fault_id == "duplicate_node_name":
        obs.nodes_early = obs.nodes_early.replace("/driver_node\n", "", 1)
    elif fault_id == "multi_domain_same_fqn":
        obs.domain_nodes[12] = ""


@pytest.mark.parametrize("fault_id", [f["id"] for f in EXPECTED["faults"]])
def test_missing_fault_fails(fault_id: str) -> None:
    obs = _observations()
    _break(fault_id, obs)
    report = of.evaluate(EXPECTED, obs)
    assert report["failed_faults"] == [fault_id]
    assert report["ok"] is False


def test_missing_inventory_and_unexpected_exit_fail() -> None:
    obs = _observations()
    obs.nodes_early = obs.nodes_early.replace("/filter_component\n", "")
    obs.topics = obs.topics.replace("/motor/cmd_status [std_msgs/msg/String]\n", "")
    obs.launch_log.append((5.0, DIED.replace("transient_node", "driver_node")))
    report = of.evaluate(EXPECTED, obs)
    assert report["missing_nodes"] == ["/filter_component"]
    assert report["missing_topics"] == ["/motor/cmd_status [std_msgs/msg/String]"]
    assert len(report["unexpected_exits"]) == 1
    assert report["ok"] is False


def test_nothing_observed_fails_every_fault() -> None:
    report = of.evaluate(EXPECTED, of.Observations())
    assert len(report["failed_faults"]) == len(EXPECTED["faults"])
    assert report["ok"] is False


def test_lifecycle_configure_retries_after_node_not_found(monkeypatch: pytest.MonkeyPatch) -> None:
    # Regression: on main CI (jazzy, ubuntu-24.04) the one-shot configure printed
    # "Node not found", so /motor/cmd_status never appeared and the step failed.
    replies = iter(["Node not found\n", "Node not found\n", "Transitioning successful\n"])
    calls: list[list[str]] = []

    def fake_run_cli(args: list[str], domain_id: int, timeout: float = 0.0) -> str:
        calls.append(list(args))
        return next(replies)

    monkeypatch.setattr(of, "run_cli", fake_run_cli)
    monkeypatch.setattr(of.time, "sleep", lambda _s: None)
    of.Collector(EXPECTED, 77)._configure_lifecycle_nodes()
    configure_calls = [c for c in calls if c[:2] == ["lifecycle", "set"]]
    assert len(configure_calls) == 3
    assert configure_calls[-1][-2:] == ["/motor_lifecycle_node", "configure"]


@pytest.mark.parametrize(
    ("text", "done"),
    [
        ("Transitioning successful\n", True),
        ("Unknown transition requested, available ones are:\n- activate [3]\n", True),
        ("Node not found\n", False),
        ("Transitioning failed\n", False),
        ("", False),
    ],
)
def test_lifecycle_configured(text: str, done: bool) -> None:
    assert of.lifecycle_configured(text) is done
