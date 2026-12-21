# ruff: noqa: S101
"""Static structural checks for the mixed_robot_ws fixture (no ROS required)."""

from __future__ import annotations

import ast
import py_compile
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = next(
    (p for p in Path(__file__).resolve().parents if (p / "examples" / "mixed_robot_ws").is_dir()),
    Path(__file__).resolve().parents[3],
)
FIXTURE_ROOT = REPO_ROOT / "examples" / "mixed_robot_ws"
SRC_ROOT = FIXTURE_ROOT / "src"

EXPECTED_PACKAGES: dict[str, str] = {
    "mixed_robot_interfaces": "ament_cmake",
    "mixed_robot_py": "ament_python",
    "mixed_robot_cpp": "ament_cmake",
    "mixed_robot_bringup": "ament_cmake",
}

EXPECTED_INTERFACE_SPECS: dict[str, list[str]] = {
    "msg/SensorFrame.msg": [
        "std_msgs/Header header",
        "uint32 seq_id",
        "string sensor_name",
        "uint8 STATUS_OK=0",
        "uint8 STATUS_DEGRADED=1",
        "uint8 status",
        "bool valid",
        "float32[4] calibration",
        "float64[] measurements",
    ],
    "msg/Detection.msg": [
        "string label",
        "float32 confidence",
        "float32[4] bbox",
    ],
    "msg/DetectionArray.msg": [
        "SensorFrame frame",
        "Detection[] detections",
    ],
    "srv/SetMode.srv": [
        "uint8 MODE_IDLE=0",
        "uint8 MODE_ACTIVE=1",
        "uint8 mode",
        "string reason",
        "---",
        "bool accepted",
        "string message",
    ],
    "action/NavigateTrack.action": [
        "string track_id",
        "float32 max_speed",
        "---",
        "bool success",
        "string summary",
        "---",
        "float32 progress",
    ],
}


def _load_yaml(path: Path) -> Any:
    # PyYAML is required (dev group / python3-yaml): fail loudly instead of skipping.
    import yaml

    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _non_empty_lines(path: Path) -> list[str]:
    return [
        line.strip()
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]


@pytest.mark.parametrize(("pkg_name", "expected_build_type"), sorted(EXPECTED_PACKAGES.items()))
def test_package_xml_valid(pkg_name: str, expected_build_type: str) -> None:
    package_xml = SRC_ROOT / pkg_name / "package.xml"
    assert package_xml.is_file(), f"Missing {package_xml}"

    root = ET.parse(package_xml).getroot()  # noqa: S314 - static local fixture XML
    assert root.tag == "package"
    assert root.attrib.get("format") == "3"
    assert root.findtext("name") == pkg_name
    assert root.findtext("license") == "MIT"

    build_type = root.find("./export/build_type")
    assert build_type is not None
    assert build_type.text == expected_build_type


@pytest.mark.parametrize(("rel_path", "expected_lines"), sorted(EXPECTED_INTERFACE_SPECS.items()))
def test_interface_definitions(rel_path: str, expected_lines: list[str]) -> None:
    iface_file = SRC_ROOT / "mixed_robot_interfaces" / rel_path
    assert iface_file.is_file(), f"Missing {iface_file}"
    assert _non_empty_lines(iface_file) == expected_lines


def test_interfaces_cmake_registers_all_interfaces() -> None:
    cmake_text = (SRC_ROOT / "mixed_robot_interfaces" / "CMakeLists.txt").read_text(
        encoding="utf-8"
    )
    assert "find_package(rosidl_default_generators REQUIRED)" in cmake_text
    assert "find_package(std_msgs REQUIRED)" in cmake_text
    assert "ament_export_dependencies(rosidl_default_runtime)" in cmake_text
    for rel_path in EXPECTED_INTERFACE_SPECS:
        assert f'"{rel_path}"' in cmake_text


def test_python_package_layout() -> None:
    pkg_dir = SRC_ROOT / "mixed_robot_py"
    assert (pkg_dir / "setup.py").is_file()
    assert (pkg_dir / "setup.cfg").is_file()
    assert (pkg_dir / "resource" / "mixed_robot_py").is_file()
    for module in ("__init__.py", "camera_publisher.py", "object_detector.py", "fault_injector.py"):
        assert (pkg_dir / "mixed_robot_py" / module).is_file()


def test_cpp_package_layout_and_headers() -> None:
    pkg_dir = SRC_ROOT / "mixed_robot_cpp"
    cmake_text = (pkg_dir / "CMakeLists.txt").read_text(encoding="utf-8")
    assert "ament_target_dependencies(" in cmake_text
    assert "CMAKE_CXX_STANDARD 17" in cmake_text
    assert (
        'rclcpp_components_register_nodes(filter_component "mixed_robot_cpp::FilterComponent")'
        in cmake_text
    )

    driver_cpp = (pkg_dir / "src" / "driver_node.cpp").read_text(encoding="utf-8")
    assert '#include "rclcpp/rclcpp.hpp"' in driver_cpp
    assert "/diagnostics_bus" in driver_cpp
    assert "/detections" in driver_cpp
    assert "/driver/set_mode" in driver_cpp

    filter_hpp = (pkg_dir / "include" / "mixed_robot_cpp" / "filter_component.hpp").read_text(
        encoding="utf-8"
    )
    filter_cpp = (pkg_dir / "src" / "filter_component.cpp").read_text(encoding="utf-8")
    assert '#include "rclcpp/rclcpp.hpp"' in filter_hpp
    assert '#include "rclcpp_components/register_node_macro.hpp"' in filter_cpp
    assert "RCLCPP_COMPONENTS_REGISTER_NODE(mixed_robot_cpp::FilterComponent)" in filter_cpp

    lifecycle_cpp = (pkg_dir / "src" / "motor_lifecycle_node.cpp").read_text(encoding="utf-8")
    assert '#include "rclcpp_lifecycle/lifecycle_node.hpp"' in lifecycle_cpp
    for cb in ("on_configure", "on_activate", "on_deactivate", "on_cleanup", "on_shutdown"):
        assert cb in lifecycle_cpp
    assert "/motor/cmd_status" in lifecycle_cpp


def test_perception_launch_xml_valid() -> None:
    xml_path = SRC_ROOT / "mixed_robot_bringup" / "launch" / "perception.launch.xml"
    root = ET.parse(xml_path).getroot()  # noqa: S314 - static local fixture XML
    assert root.tag == "launch"

    nodes = root.findall("node")
    execs = {n.attrib.get("exec") for n in nodes}
    assert {"camera_publisher", "object_detector"} <= execs

    fault_camera = [
        n
        for n in nodes
        if n.attrib.get("exec") == "camera_publisher"
        and n.attrib.get("if") == "$(var enable_faults)"
    ]
    assert len(fault_camera) == 1
    assert any(
        p.attrib.get("name") == "qos_reliability" and p.attrib.get("value") == "best_effort"
        for p in fault_camera[0].findall("param")
    )

    fault_detector = [
        n
        for n in nodes
        if n.attrib.get("exec") == "object_detector"
        and n.attrib.get("if") == "$(var enable_faults)"
    ]
    assert len(fault_detector) == 1
    assert any(
        r.attrib.get("from") == "/detections" and r.attrib.get("to") == "/detections_remapped_away"
        for r in fault_detector[0].findall("remap")
    )


def test_control_launch_yaml_valid() -> None:
    yaml_path = SRC_ROOT / "mixed_robot_bringup" / "launch" / "control.launch.yaml"
    data = _load_yaml(yaml_path)
    assert isinstance(data, dict)
    entries = data.get("launch")
    assert isinstance(entries, list)

    nodes = [item["node"] for item in entries if isinstance(item, dict) and "node" in item]
    execs = {node.get("exec") for node in nodes}
    assert {
        "driver_node",
        "motor_lifecycle_node",
        "fault_injector",
        "static_transform_publisher",
    } <= execs

    fault_modes = {
        p.get("value")
        for node in nodes
        if node.get("exec") == "fault_injector"
        for p in node.get("param", [])
        if p.get("name") == "fault_mode"
    }
    assert fault_modes == {"type_mismatch", "exit_after", "duplicate_name"}

    duplicate_nodes = [
        node
        for node in nodes
        if node.get("exec") == "fault_injector" and node.get("name") == "driver_node"
    ]
    assert len(duplicate_nodes) == 1

    tf_nodes = [node for node in nodes if node.get("exec") == "static_transform_publisher"]
    assert len(tf_nodes) == 1
    assert "orphan_lidar_link" in str(tf_nodes[0].get("args", ""))


def test_robot_params_yaml_valid() -> None:
    params_path = SRC_ROOT / "mixed_robot_bringup" / "config" / "robot_params.yaml"
    data = _load_yaml(params_path)
    assert isinstance(data, dict)
    for node_name in (
        "camera_publisher",
        "object_detector",
        "driver_node",
        "motor_lifecycle_node",
        "filter_component",
    ):
        assert isinstance(data.get(node_name), dict)
        assert isinstance(data[node_name].get("ros__parameters"), dict)


def test_python_files_parse_and_compile(tmp_path: Path) -> None:
    py_files = sorted(FIXTURE_ROOT.rglob("*.py"))
    assert py_files
    for idx, py_file in enumerate(py_files):
        source = py_file.read_text(encoding="utf-8")
        assert "from __future__ import annotations" in source, (
            f"Missing future annotations: {py_file}"
        )
        ast.parse(source, filename=str(py_file))
        py_compile.compile(str(py_file), cfile=str(tmp_path / f"mod_{idx}.pyc"), doraise=True)

    robot_launch = (SRC_ROOT / "mixed_robot_bringup" / "launch" / "robot.launch.py").read_text(
        encoding="utf-8"
    )
    assert "perception.launch.xml" in robot_launch
    assert "control.launch.yaml" in robot_launch

    scenario_launch = (
        SRC_ROOT / "mixed_robot_bringup" / "launch" / "faults_scenario.launch.py"
    ).read_text(encoding="utf-8")
    assert "robot.launch.py" in scenario_launch
    assert "component_container" in scenario_launch
    assert "mixed_robot_cpp::FilterComponent" in scenario_launch
    assert "ROS_DOMAIN_ID" in scenario_launch


def test_expected_observations_matches_readme_faults() -> None:
    readme_text = (FIXTURE_ROOT / "README.md").read_text(encoding="utf-8")
    table_section = readme_text.split("**Deliberate faults**", maxsplit=1)[1].split(
        "## Target platforms", maxsplit=1
    )[0]
    readme_codes = set(re.findall(r"`([A-Z]+_[A-Z_]+)`", table_section))
    assert readme_codes == {
        "QOS_INCOMPATIBLE",
        "TYPE_MISMATCH",
        "DECLARED_NOT_LIVE",
        "MISSING_NODE",
        "NODE_CRASHED",
        "TF_ORPHAN",
        "DUPLICATE_NODE_NAME",
    }

    obs = _load_yaml(FIXTURE_ROOT / "expected_observations.yaml")
    assert obs["fixture_name"] == "mixed_robot_ws"
    faults = obs["faults"]
    assert len(faults) == 7

    obs_codes = {code for fault in faults for code in fault.get("expected_checks", [])}
    assert readme_codes == obs_codes

    no_warning_faults = [f for f in faults if f.get("expect_no_warning") is True]
    assert len(no_warning_faults) == 1
    assert no_warning_faults[0]["id"] == "multi_domain_same_fqn"


def test_no_forbidden_references() -> None:
    for path in sorted(FIXTURE_ROOT.rglob("*")):
        if not path.is_file() or "__pycache__" in path.parts:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        assert "astreo" not in text.lower(), f"Forbidden reference found in {path}"


def test_every_fault_has_reproduction_command_and_expected_observation() -> None:
    obs = _load_yaml(FIXTURE_ROOT / "expected_observations.yaml")
    faults = obs["faults"]
    assert len(faults) == 7
    ids = [fault["id"] for fault in faults]
    assert len(set(ids)) == len(ids)

    for fault in faults:
        fid = fault["id"]
        command = fault.get("reproduction_command")
        assert isinstance(command, str) and command.strip(), f"{fid}: missing reproduction_command"
        assert command.split()[0] == "ros2", f"{fid}: reproduction must be a ros2 command"
        assert fault.get("summary"), f"{fid}: missing summary"
        assert fault.get("subjects"), f"{fid}: missing subjects"
        assert fault.get("trigger"), f"{fid}: missing trigger"
        if fault.get("expect_no_warning") is True:
            # Expected observation: nothing flagged; instances stay separate.
            assert fault["expected_checks"] == [], f"{fid}: no-warning fault lists checks"
            assert fault.get("expect_separate_runtime_instances") is True
        else:
            checks = fault.get("expected_checks")
            assert isinstance(checks, list) and checks, f"{fid}: missing expected_checks"
            assert all(re.fullmatch(r"[A-Z]+(_[A-Z]+)+", c) for c in checks)


def test_same_fqn_in_two_domains_case() -> None:
    obs = _load_yaml(FIXTURE_ROOT / "expected_observations.yaml")
    case = next(f for f in obs["faults"] if f["id"] == "multi_domain_same_fqn")
    assert case["subjects"]["fqn"] == "/camera_publisher"
    assert case["subjects"]["domains"] == [11, 12]
    assert case["expect_no_warning"] is True
    assert case["expect_separate_runtime_instances"] is True
    assert "enable_multi_domain:=true" in case["reproduction_command"]
    manual = case["manual_commands"]
    assert len(manual) == 2
    assert any("ROS_DOMAIN_ID=11" in cmd for cmd in manual)
    assert any("ROS_DOMAIN_ID=12" in cmd for cmd in manual)

    launch = (SRC_ROOT / "mixed_robot_bringup" / "launch" / "faults_scenario.launch.py").read_text(
        encoding="utf-8"
    )
    assert "enable_multi_domain" in launch
    assert "ROS_DOMAIN_ID" in launch
