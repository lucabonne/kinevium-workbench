"""Tests for RosbagsDecoder (D32, §7.4) and MCAP plugin checks (D36, §10.1)."""

from __future__ import annotations

import importlib
import math
import os
import subprocess
import sys
import time
import types
from pathlib import Path
from typing import Any

import pytest

from kinevium_core.decoding import (
    HUMBLE_MCAP_INSTALL_CMD,
    McapUnavailableError,
    MessageDecoder,
    RosbagsDecoder,
    check_mcap_plugin,
    ensure_mcap_recording_allowed,
)
from kinevium_core.decoding import mcap_check as mcap_check_mod
from kinevium_core.decoding import rosbags_decoder as rosbags_decoder_mod

REPO_ROOT = Path(__file__).resolve().parents[3]
INTERFACES_DIR = REPO_ROOT / "examples" / "mixed_robot_ws" / "src" / "mixed_robot_interfaces"


def _rosbags_available() -> bool:
    try:
        importlib.import_module("rosbags.typesys")
    except ImportError:
        return False
    return True


def _ros2_generated_available() -> bool:
    try:
        importlib.import_module("rclpy.serialization")
        importlib.import_module("mixed_robot_interfaces.msg")
    except ImportError:
        return False
    return True


def _skip_without(available: bool, required_by: str) -> bool:
    """Skip when a dependency is missing, unless CI says it must be there: then the test fails."""
    return not available and os.environ.get(required_by) != "1"


needs_rosbags = pytest.mark.skipif(
    _skip_without(_rosbags_available(), "KINEVIUM_REQUIRE_ROSBAGS"),
    reason="rosbags not installed in this environment",
)


def _sample_sensor_frame(measurement_count: int = 3) -> dict[str, Any]:
    return {
        "header": {
            "stamp": {"sec": 1700000123, "nanosec": 456789000},
            "frame_id": "camera_optical_frame",
        },
        "seq_id": 42,
        "sensor_name": "front_cam",
        "status": 1,
        "valid": True,
        "calibration": [1.0, 2.5, -3.25, 0.5],
        "measurements": [float(i) * 0.125 for i in range(measurement_count)],
    }


def _sample_detection_array(
    *,
    detection_count: int = 2,
    measurement_count: int = 3,
) -> dict[str, Any]:
    return {
        "frame": _sample_sensor_frame(measurement_count=measurement_count),
        "detections": [
            {
                "label": f"object_{i}",
                "confidence": 0.75 + (i % 10) * 0.02,
                "bbox": [float(i), 2.0, 10.5, 20.25],
            }
            for i in range(detection_count)
        ],
    }


def test_decoder_implements_protocol() -> None:
    decoder = RosbagsDecoder()
    assert isinstance(decoder, MessageDecoder)


def test_graceful_fallback_without_rosbags(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rosbags_decoder_mod, "_load_rosbags_backend", lambda _d, _m=None: None)
    decoder = RosbagsDecoder()
    assert decoder.available is False
    assert decoder.decoder_id == "rosbags:unavailable"
    assert decoder.api_version is None
    assert decoder.rosbags_version is None

    msg_text = (INTERFACES_DIR / "msg" / "SensorFrame.msg").read_text(encoding="utf-8")
    decoder.register_msg("mixed_robot_interfaces/msg/SensorFrame", msg_text)
    assert decoder.has_schema("mixed_robot_interfaces/msg/SensorFrame")

    srv_text = (INTERFACES_DIR / "srv" / "SetMode.srv").read_text(encoding="utf-8")
    srv_parts = decoder.register_srv("mixed_robot_interfaces/srv/SetMode", srv_text)
    assert srv_parts == [
        "mixed_robot_interfaces/srv/SetMode_Request",
        "mixed_robot_interfaces/srv/SetMode_Response",
    ]

    act_text = (INTERFACES_DIR / "action" / "NavigateTrack.action").read_text(encoding="utf-8")
    act_parts = decoder.register_action("mixed_robot_interfaces/action/NavigateTrack", act_text)
    assert act_parts == [
        "mixed_robot_interfaces/action/NavigateTrack_Goal",
        "mixed_robot_interfaces/action/NavigateTrack_Result",
        "mixed_robot_interfaces/action/NavigateTrack_Feedback",
    ]

    res_def = decoder.decode("mixed_robot_interfaces/msg/SensorFrame", b"\x00\x01\x00\x00")
    assert res_def.status == "definition_only"
    assert res_def.reason is not None and "not installed" in res_def.reason

    res_srv = decoder.decode("mixed_robot_interfaces/srv/SetMode_Request", b"\x00\x01\x00\x00")
    assert res_srv.status == "definition_only"

    res_missing = decoder.decode("unknown_pkg/msg/Missing", b"\x00\x01\x00\x00")
    assert res_missing.status == "unresolved"

    with pytest.raises(RuntimeError, match="rosbags is not installed"):
        decoder.register_idl("module x { module msg { struct S { int32 a; }; }; };")


def test_legacy_0_9_backend_adapter(monkeypatch: pytest.MonkeyPatch) -> None:
    store: dict[str, Any] = {}

    fake_typesys = types.ModuleType("rosbags.typesys")
    fake_typesys.types = store  # type: ignore[attr-defined]
    fake_typesys.get_types_from_msg = lambda _text, name: {name: ("ast", _text)}  # type: ignore[attr-defined]
    fake_typesys.get_types_from_idl = lambda _text: {"idl_pkg/msg/X": ("ast",)}  # type: ignore[attr-defined]

    def _register_types(typs: dict[str, Any]) -> None:
        store.update(typs)

    def _serialize_cdr(message: Any, typename: str) -> bytes:
        assert typename in store
        return str(message).encode("utf-8")

    def _deserialize_cdr(rawdata: bytes, typename: str) -> Any:
        assert typename in store

        class _FakeMsg:
            __msgtype__ = typename

        return _FakeMsg()

    fake_typesys.register_types = _register_types  # type: ignore[attr-defined]
    fake_typesys.serialize_cdr = _serialize_cdr  # type: ignore[attr-defined]
    fake_typesys.deserialize_cdr = _deserialize_cdr  # type: ignore[attr-defined]

    orig_import = importlib.import_module

    def _fake_import(name: str, package: str | None = None) -> Any:
        if name == "rosbags.typesys":
            return fake_typesys
        return orig_import(name, package)

    monkeypatch.setattr(rosbags_decoder_mod.importlib, "import_module", _fake_import)
    backend = rosbags_decoder_mod._load_rosbags_backend("humble")
    assert backend is not None
    assert backend.api_version == "legacy"
    assert backend.supports_hash is False
    backend.store.register({"pkg/msg/Demo": ("ast",)})
    assert "pkg/msg/Demo" in backend.store.types
    assert backend.store.hash_rihs01("pkg/msg/Demo") is None


def test_invalid_constructor_limits() -> None:
    with pytest.raises(ValueError, match="max_payload_bytes"):
        RosbagsDecoder(max_payload_bytes=0)
    with pytest.raises(ValueError, match="max_sequence_length"):
        RosbagsDecoder(max_sequence_length=0)


def test_invalid_srv_and_action_sections(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rosbags_decoder_mod, "_load_rosbags_backend", lambda _d, _m=None: None)
    decoder = RosbagsDecoder()
    with pytest.raises(ValueError, match="expected 2 sections"):
        decoder.register_srv("pkg/srv/Bad", "uint8 a\n")
    with pytest.raises(ValueError, match="expected 3 sections"):
        decoder.register_action("pkg/action/Bad", "uint8 a\n---\nbool ok\n")


def test_payload_size_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rosbags_decoder_mod, "_load_rosbags_backend", lambda _d, _m=None: None)
    decoder = RosbagsDecoder(max_payload_bytes=8)
    decoder.register_msg("pkg/msg/Tiny", "uint8 x\n")
    res = decoder.decode("pkg/msg/Tiny", b"\x00" * 16)
    assert res.status == "error"
    assert res.reason is not None and "exceeds max_payload_bytes" in res.reason
    assert res.raw_size_bytes == 16


@needs_rosbags
@pytest.mark.parametrize("distro", ["humble", "jazzy"])
def test_mixed_robot_interfaces_roundtrip(distro: str) -> None:
    decoder = RosbagsDecoder(distro=distro)
    assert decoder.available is True
    assert decoder.api_version == "modern"

    registered = decoder.register_interface_dir("mixed_robot_interfaces", INTERFACES_DIR)
    assert "mixed_robot_interfaces/msg/SensorFrame" in registered
    assert "mixed_robot_interfaces/msg/Detection" in registered
    assert "mixed_robot_interfaces/msg/DetectionArray" in registered
    assert "mixed_robot_interfaces/srv/SetMode_Request" in registered
    assert "mixed_robot_interfaces/srv/SetMode_Response" in registered
    assert "mixed_robot_interfaces/action/NavigateTrack_Goal" in registered
    assert "mixed_robot_interfaces/action/NavigateTrack_Result" in registered
    assert "mixed_robot_interfaces/action/NavigateTrack_Feedback" in registered

    # Constants on SensorFrame
    sf_consts = decoder.get_constants("mixed_robot_interfaces/msg/SensorFrame")
    assert sf_consts == {"STATUS_OK": 0, "STATUS_DEGRADED": 1}

    # SensorFrame round-trip
    sf_in = _sample_sensor_frame(measurement_count=5)
    sf_cdr = decoder.encode("mixed_robot_interfaces/msg/SensorFrame", sf_in)
    sf_out = decoder.decode("mixed_robot_interfaces/msg/SensorFrame", sf_cdr)
    assert sf_out.status == "decoded"
    assert sf_out.constants == {"STATUS_OK": 0, "STATUS_DEGRADED": 1}
    assert sf_out.type_hash is not None and sf_out.type_hash.startswith("RIHS01_")
    assert sf_out.fields["header"] == sf_in["header"]
    assert sf_out.fields["seq_id"] == 42
    assert sf_out.fields["sensor_name"] == "front_cam"
    assert sf_out.fields["status"] == 1
    assert sf_out.fields["valid"] is True
    assert [round(x, 5) for x in sf_out.fields["calibration"]] == sf_in["calibration"]
    assert sf_out.fields["measurements"] == sf_in["measurements"]

    # DetectionArray nested message + arrays round-trip
    da_in = _sample_detection_array(detection_count=3, measurement_count=4)
    da_cdr = decoder.encode("mixed_robot_interfaces/msg/DetectionArray", da_in)
    da_out = decoder.decode("mixed_robot_interfaces/msg/DetectionArray", da_cdr)
    assert da_out.status == "decoded"
    assert da_out.fields["frame"]["sensor_name"] == "front_cam"
    assert len(da_out.fields["detections"]) == 3
    for idx, det in enumerate(da_out.fields["detections"]):
        assert det["label"] == f"object_{idx}"
        assert math.isclose(det["confidence"], da_in["detections"][idx]["confidence"], rel_tol=1e-6)
        assert [round(x, 5) for x in det["bbox"]] == da_in["detections"][idx]["bbox"]

    # SetMode.srv Request & Response round-trip
    req_in = {"mode": 1, "reason": "operator_start"}
    req_cdr = decoder.encode("mixed_robot_interfaces/srv/SetMode_Request", req_in)
    req_out = decoder.decode("mixed_robot_interfaces/srv/SetMode_Request", req_cdr)
    assert req_out.status == "decoded"
    assert req_out.constants == {"MODE_IDLE": 0, "MODE_ACTIVE": 1}
    assert req_out.fields == req_in

    res_in = {"accepted": True, "message": "switched to active"}
    res_cdr = decoder.encode("mixed_robot_interfaces/srv/SetMode_Response", res_in)
    res_out = decoder.decode("mixed_robot_interfaces/srv/SetMode_Response", res_cdr)
    assert res_out.status == "decoded"
    assert res_out.fields == res_in

    # NavigateTrack.action Goal, Result, Feedback round-trip
    goal_in = {"track_id": "trk-09", "max_speed": 1.5}
    goal_out = decoder.decode(
        "mixed_robot_interfaces/action/NavigateTrack_Goal",
        decoder.encode("mixed_robot_interfaces/action/NavigateTrack_Goal", goal_in),
    )
    assert goal_out.status == "decoded"
    assert goal_out.fields["track_id"] == "trk-09"
    assert math.isclose(goal_out.fields["max_speed"], 1.5, rel_tol=1e-6)

    result_in = {"success": True, "summary": "arrived"}
    result_out = decoder.decode(
        "mixed_robot_interfaces/action/NavigateTrack_Result",
        decoder.encode("mixed_robot_interfaces/action/NavigateTrack_Result", result_in),
    )
    assert result_out.status == "decoded"
    assert result_out.fields == result_in

    fb_in = {"progress": 0.625}
    fb_out = decoder.decode(
        "mixed_robot_interfaces/action/NavigateTrack_Feedback",
        decoder.encode("mixed_robot_interfaces/action/NavigateTrack_Feedback", fb_in),
    )
    assert fb_out.status == "decoded"
    assert math.isclose(fb_out.fields["progress"], 0.625, rel_tol=1e-6)


@needs_rosbags
def test_rosbags_idl_and_edge_cases() -> None:
    decoder = RosbagsDecoder(distro="jazzy")
    idl_text = """
    module custom_idl {
      module msg {
        module Telemetry_Constants {
          const uint8 LEVEL_WARN = 2;
        };
        struct Telemetry {
          string name;
          sequence<float, 4> bounded_vals;
          double fixed_vals[2];
          sequence<int32> unbounded_vals;
        };
      };
    };
    """
    names = decoder.register_idl(idl_text)
    assert names == ["custom_idl/msg/Telemetry"]
    sample = {
        "name": "imu",
        "bounded_vals": [0.5, 1.5, 2.5],
        "fixed_vals": [3.25, -4.5],
        "unbounded_vals": [10, 20, 30, 40],
    }
    raw = decoder.encode("custom_idl/msg/Telemetry", sample)
    decoded = decoder.decode("custom_idl/msg/Telemetry", raw)
    assert decoded.status == "decoded"
    assert decoded.constants == {"LEVEL_WARN": 2}
    assert decoded.fields == sample

    # Corrupt / truncated CDR payload returns error status
    corrupt = decoder.decode("custom_idl/msg/Telemetry", b"\x00\x01\x00\x00\xff")
    assert corrupt.status == "error"

    # Unregistered schema returns unresolved
    missing = decoder.decode("custom_idl/msg/DoesNotExist", b"\x00\x01\x00\x00")
    assert missing.status == "unresolved"

    # Missing nested dependency returns unresolved
    decoder.register_msg("broken_pkg/msg/Wrapper", "ghost_pkg/msg/Ghost ghost\n")
    unresolved_nested = decoder.decode("broken_pkg/msg/Wrapper", b"\x00\x01\x00\x00")
    assert unresolved_nested.status == "unresolved"
    assert unresolved_nested.reason is not None
    assert "ghost_pkg/msg/Ghost" in unresolved_nested.reason

    # wstring field is explicitly flagged as definition_only (known rosbags limitation)
    decoder.register_msg("limit_pkg/msg/Wide", "wstring text\n")
    wide = decoder.decode("limit_pkg/msg/Wide", b"\x00\x01\x00\x00")
    assert wide.status == "definition_only"
    assert wide.reason is not None and "wstring" in wide.reason


@needs_rosbags
def test_rosbags_limitation_fallbacks() -> None:
    """P0-10: pin the recorded fallback for the two known rosbags limitations.

    Bounded sequences: rosbags does not enforce the upper bound, so an over-length
    recorded sequence decodes with every recorded element (shown as recorded, never
    truncated or silently dropped). Default values: CDR carries every field, so a
    recorded value always wins and the ignored ``.msg`` default cannot change a
    decoded message.
    """
    decoder = RosbagsDecoder(distro="jazzy")
    decoder.register_msg(
        "limit_pkg/msg/Limits",
        "float32[<=4] bounded\nint32 count 5\n",
    )
    over_bound = {"bounded": [1.0, 2.0, 3.0, 4.0, 5.0], "count": 7}
    raw = decoder.encode("limit_pkg/msg/Limits", over_bound)
    decoded = decoder.decode("limit_pkg/msg/Limits", raw)
    assert decoded.status == "decoded"
    assert decoded.fields["bounded"] == [1.0, 2.0, 3.0, 4.0, 5.0]
    assert decoded.fields["count"] == 7

    zero = decoder.decode(
        "limit_pkg/msg/Limits",
        decoder.encode("limit_pkg/msg/Limits", {"bounded": [], "count": 0}),
    )
    assert zero.status == "decoded"
    assert zero.fields["count"] == 0  # the recorded 0, not the .msg default 5


@needs_rosbags
def test_rosbags_preview_rate_benchmark() -> None:
    decoder = RosbagsDecoder(distro="jazzy")
    decoder.register_interface_dir("mixed_robot_interfaces", INTERFACES_DIR)

    ordinary_cdr = decoder.encode(
        "mixed_robot_interfaces/msg/SensorFrame",
        _sample_sensor_frame(measurement_count=16),
    )
    heavy_cdr = decoder.encode(
        "mixed_robot_interfaces/msg/DetectionArray",
        _sample_detection_array(detection_count=100, measurement_count=4096),
    )

    ordinary_iters = 500
    t0 = time.perf_counter()
    for _ in range(ordinary_iters):
        res = decoder.decode("mixed_robot_interfaces/msg/SensorFrame", ordinary_cdr)
        assert res.status == "decoded"
    ordinary_elapsed = time.perf_counter() - t0
    ordinary_hz = ordinary_iters / ordinary_elapsed

    heavy_iters = 50
    t1 = time.perf_counter()
    for _ in range(heavy_iters):
        res = decoder.decode("mixed_robot_interfaces/msg/DetectionArray", heavy_cdr)
        assert res.status == "decoded"
    heavy_elapsed = time.perf_counter() - t1
    heavy_hz = heavy_iters / heavy_elapsed

    print(
        f"\n[rosbags {decoder.rosbags_version}] "
        f"ordinary SensorFrame ({len(ordinary_cdr)} B): {ordinary_hz:.1f} Hz "
        f"({ordinary_elapsed * 1000 / ordinary_iters:.3f} ms/msg); "
        f"heavy DetectionArray ({len(heavy_cdr)} B): {heavy_hz:.1f} Hz "
        f"({heavy_elapsed * 1000 / heavy_iters:.3f} ms/msg)"
    )

    assert ordinary_hz >= 5.0
    assert heavy_hz >= 1.0


def _fill_sensor_frame(msg: Any, *, frame_id: str, seq_id: int) -> None:
    msg.header.frame_id = frame_id
    msg.seq_id = seq_id
    msg.sensor_name = "lidar"
    msg.status = 0
    msg.valid = True
    msg.calibration = [0.25, 0.5, 0.75, 1.0]
    msg.measurements = [1.5, 2.5, 3.5]


def _expected_sensor_frame(*, frame_id: str, seq_id: int) -> dict[str, Any]:
    return {
        "header": {"stamp": {"sec": 0, "nanosec": 0}, "frame_id": frame_id},
        "seq_id": seq_id,
        "sensor_name": "lidar",
        "status": 0,
        "valid": True,
        "calibration": [0.25, 0.5, 0.75, 1.0],
        "measurements": [1.5, 2.5, 3.5],
    }


def _build_sensor_frame(ros: Any) -> tuple[Any, dict[str, Any]]:
    msg = ros.msg.SensorFrame()
    _fill_sensor_frame(msg, frame_id="ci_frame", seq_id=7)
    return msg, _expected_sensor_frame(frame_id="ci_frame", seq_id=7)


def _build_detection(ros: Any) -> tuple[Any, dict[str, Any]]:
    msg = ros.msg.Detection()
    msg.label = "cone"
    msg.confidence = 0.5
    msg.bbox = [1.0, 2.0, 3.5, 4.25]
    return msg, {"label": "cone", "confidence": 0.5, "bbox": [1.0, 2.0, 3.5, 4.25]}


def _build_detection_array(ros: Any) -> tuple[Any, dict[str, Any]]:
    msg = ros.msg.DetectionArray()
    _fill_sensor_frame(msg.frame, frame_id="array_frame", seq_id=9)
    first = ros.msg.Detection()
    first.label = "a"
    first.confidence = 0.25
    first.bbox = [0.0, 1.0, 2.0, 3.0]
    second = ros.msg.Detection()
    second.label = "b"
    second.confidence = 0.75
    second.bbox = [4.0, 5.0, 6.0, 7.0]
    msg.detections = [first, second]
    expected = {
        "frame": _expected_sensor_frame(frame_id="array_frame", seq_id=9),
        "detections": [
            {"label": "a", "confidence": 0.25, "bbox": [0.0, 1.0, 2.0, 3.0]},
            {"label": "b", "confidence": 0.75, "bbox": [4.0, 5.0, 6.0, 7.0]},
        ],
    }
    return msg, expected


def _build_set_mode_request(ros: Any) -> tuple[Any, dict[str, Any]]:
    msg = ros.srv.SetMode.Request()
    msg.mode = 1
    msg.reason = "operator"
    return msg, {"mode": 1, "reason": "operator"}


def _build_set_mode_response(ros: Any) -> tuple[Any, dict[str, Any]]:
    msg = ros.srv.SetMode.Response()
    msg.accepted = True
    msg.message = "ok"
    return msg, {"accepted": True, "message": "ok"}


def _build_navigate_goal(ros: Any) -> tuple[Any, dict[str, Any]]:
    msg = ros.action.NavigateTrack.Goal()
    msg.track_id = "track_1"
    msg.max_speed = 1.5
    return msg, {"track_id": "track_1", "max_speed": 1.5}


def _build_navigate_result(ros: Any) -> tuple[Any, dict[str, Any]]:
    msg = ros.action.NavigateTrack.Result()
    msg.success = True
    msg.summary = "arrived"
    return msg, {"success": True, "summary": "arrived"}


def _build_navigate_feedback(ros: Any) -> tuple[Any, dict[str, Any]]:
    msg = ros.action.NavigateTrack.Feedback()
    msg.progress = 0.5
    return msg, {"progress": 0.5}


_CROSSCHECK_CASES = {
    "SensorFrame": ("mixed_robot_interfaces/msg/SensorFrame", _build_sensor_frame),
    "Detection": ("mixed_robot_interfaces/msg/Detection", _build_detection),
    "DetectionArray": ("mixed_robot_interfaces/msg/DetectionArray", _build_detection_array),
    "SetMode_Request": ("mixed_robot_interfaces/srv/SetMode_Request", _build_set_mode_request),
    "SetMode_Response": ("mixed_robot_interfaces/srv/SetMode_Response", _build_set_mode_response),
    "NavigateTrack_Goal": (
        "mixed_robot_interfaces/action/NavigateTrack_Goal",
        _build_navigate_goal,
    ),
    "NavigateTrack_Result": (
        "mixed_robot_interfaces/action/NavigateTrack_Result",
        _build_navigate_result,
    ),
    "NavigateTrack_Feedback": (
        "mixed_robot_interfaces/action/NavigateTrack_Feedback",
        _build_navigate_feedback,
    ),
}


@pytest.mark.skipif(
    _skip_without(_rosbags_available(), "KINEVIUM_REQUIRE_ROSBAGS")
    or _skip_without(_ros2_generated_available(), "KINEVIUM_REQUIRE_ROS2_TYPESUPPORT"),
    reason="requires both rosbags and built mixed_robot_interfaces ROS 2 Python bindings",
)
@pytest.mark.parametrize("case", sorted(_CROSSCHECK_CASES))
def test_crosscheck_against_ros2_generated_typesupport(case: str) -> None:
    """ROS-generated type support serialises; rosbags must decode to identical fields."""
    distro = os.environ.get("ROS_DISTRO", "").strip().lower()
    if not distro:
        assert os.environ.get("KINEVIUM_REQUIRE_ROS2_TYPESUPPORT") != "1", "ROS_DISTRO is not set"
        pytest.skip("ROS_DISTRO is not set; cannot select the matching rosbags typestore")

    rclpy_ser = importlib.import_module("rclpy.serialization")
    ros = types.SimpleNamespace(
        msg=importlib.import_module("mixed_robot_interfaces.msg"),
        srv=importlib.import_module("mixed_robot_interfaces.srv"),
        action=importlib.import_module("mixed_robot_interfaces.action"),
    )
    schema, builder = _CROSSCHECK_CASES[case]
    ros_msg, expected = builder(ros)
    cdr_bytes = bytes(rclpy_ser.serialize_message(ros_msg))

    decoder = RosbagsDecoder(distro=distro)
    decoder.register_interface_dir("mixed_robot_interfaces", INTERFACES_DIR)
    decoded = decoder.decode(schema, cdr_bytes)

    assert decoded.status == "decoded", decoded.reason
    assert decoded.fields == expected


def test_mcap_check_humble_missing_refuses_with_exact_command(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _forbid_install(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError(f"mcap_check must never invoke subprocess: {args}")

    monkeypatch.setattr(subprocess, "run", _forbid_install)
    status = check_mcap_plugin(
        "humble",
        ament_prefixes=[tmp_path],
        query_rosbag2=False,
        query_dpkg=False,
    )
    assert status.available is False
    assert status.recording_allowed is False
    assert status.source == "none"
    assert status.package_name == "ros-humble-rosbag2-storage-mcap"
    assert status.install_command == HUMBLE_MCAP_INSTALL_CMD
    assert status.install_command == "sudo apt install ros-humble-rosbag2-storage-mcap"
    assert status.refusal_reason is not None
    assert HUMBLE_MCAP_INSTALL_CMD in status.refusal_reason

    with pytest.raises(McapUnavailableError) as exc_info:
        ensure_mcap_recording_allowed(status)
    assert exc_info.value.status == status


def test_mcap_check_jazzy_and_unknown_distro(tmp_path: Path) -> None:
    jazzy = check_mcap_plugin(
        "jazzy",
        ament_prefixes=[tmp_path],
        query_rosbag2=False,
        query_dpkg=False,
    )
    assert jazzy.available is False
    assert jazzy.install_command == "sudo apt install ros-jazzy-rosbag2-storage-mcap"

    unknown = check_mcap_plugin(
        "bad;distro",
        ament_prefixes=[tmp_path],
        query_rosbag2=False,
        query_dpkg=False,
    )
    assert unknown.available is False
    assert unknown.distro == "unknown"
    assert unknown.install_command is None
    assert unknown.recording_allowed is False


def test_mcap_check_detects_ament_index_and_rosbag2_py(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    marker = tmp_path / "share" / "ament_index" / "resource_index" / "packages"
    marker.mkdir(parents=True)
    (marker / "rosbag2_storage_mcap").write_text("", encoding="utf-8")

    found_ament = check_mcap_plugin(
        "humble",
        ament_prefixes=[tmp_path],
        query_rosbag2=False,
        query_dpkg=False,
    )
    assert found_ament.available is True
    assert found_ament.recording_allowed is True
    assert found_ament.source == "ament_index"
    assert found_ament.install_command is None
    ensure_mcap_recording_allowed(found_ament)

    fake_rosbag2 = types.ModuleType("rosbag2_py")
    fake_rosbag2.get_registered_writers = lambda: ["sqlite3", "mcap"]  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "rosbag2_py", fake_rosbag2)
    monkeypatch.setattr(mcap_check_mod.importlib, "import_module", lambda _n: fake_rosbag2)

    found_py = check_mcap_plugin(
        "humble",
        ament_prefixes=[],
        query_rosbag2=True,
        query_dpkg=False,
    )
    assert found_py.available is True
    assert found_py.source == "rosbag2_py"
