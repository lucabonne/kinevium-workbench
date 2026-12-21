"""Compatibility matrix tests (D72 regression scenario #6) and probe script checks."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from kinevium_core.decoding import (
    REFERENCE_COMBINATIONS,
    CompatibilityEntry,
    format_matrix_table,
    format_support_summary,
    is_feature_supported,
    normalize_arch,
    resolve_entry,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
PROBE_SCRIPT = REPO_ROOT / "scripts" / "probe_compat.sh"


def test_d72_scenario_6_no_cross_arch_or_cross_distro_extrapolation() -> None:
    """D72 regression scenario #6: verified on one arch never implies another arch."""
    matrix = [
        CompatibilityEntry(
            feature="rmw_zenoh",
            distro="jazzy",
            os_release="24.04",
            arch="x86_64",
            status="verified",
            evidence_ref="ci:run-12345@deadbeef",
            versions={"ros-jazzy-rmw-zenoh-cpp": "0.1.0"},
            notes="synthetic fixture verified on x86_64",
        ),
        CompatibilityEntry(
            feature="rmw_zenoh",
            distro="jazzy",
            os_release="24.04",
            arch="aarch64",
            status="untested",
            notes="pending ARM64 hardware probe",
        ),
        CompatibilityEntry(
            feature="zenoh-bridge-ros2dds",
            distro="humble",
            os_release="22.04",
            arch="aarch64",
            status="verified",
            evidence_ref="hw:jetson-01@cafebabe",
            versions={"zenoh-bridge-ros2dds": "1.0.0"},
            notes="synthetic fixture verified on aarch64",
        ),
        CompatibilityEntry(
            feature="zenoh-bridge-ros2dds",
            distro="humble",
            os_release="22.04",
            arch="x86_64",
            status="unsupported",
            notes="package unavailable in fixture",
        ),
    ]

    # rmw_zenoh verified ONLY on jazzy/x86_64
    assert is_feature_supported(matrix, "rmw_zenoh", "jazzy", "x86_64") is True
    assert is_feature_supported(matrix, "rmw_zenoh", "jazzy", "x86-64") is True
    assert is_feature_supported(matrix, "rmw_zenoh", "jazzy", "aarch64") is False
    assert is_feature_supported(matrix, "rmw_zenoh", "jazzy", "arm64") is False
    assert is_feature_supported(matrix, "rmw_zenoh", "humble", "x86_64") is False

    # zenoh-bridge-ros2dds verified ONLY on humble/aarch64 (reverse direction!)
    assert is_feature_supported(matrix, "zenoh-bridge-ros2dds", "humble", "aarch64") is True
    assert is_feature_supported(matrix, "zenoh-bridge-ros2dds", "humble", "arm64") is True
    assert is_feature_supported(matrix, "zenoh-bridge-ros2dds", "humble", "x86_64") is False
    assert is_feature_supported(matrix, "zenoh-bridge-ros2dds", "jazzy", "aarch64") is False

    # Summary formatting must NEVER claim support/verified on unverified/unsupported tuples
    verified_summary = format_support_summary(matrix, "rmw_zenoh", "jazzy", "x86_64")
    assert "verified" in verified_summary
    assert "ci:run-12345@deadbeef" in verified_summary

    untested_summary = format_support_summary(matrix, "rmw_zenoh", "jazzy", "aarch64")
    assert "untested" in untested_summary
    assert "verified" not in untested_summary
    assert "supported" not in untested_summary

    unsupported_summary = format_support_summary(matrix, "zenoh-bridge-ros2dds", "humble", "x86_64")
    assert "unsupported" in unsupported_summary
    assert "verified" not in unsupported_summary

    missing_summary = format_support_summary(matrix, "rmw_zenoh", "humble", "x86_64")
    assert "untested" in missing_summary
    assert "verified" not in missing_summary

    # Table includes exact rows and statuses
    table = format_matrix_table(matrix)
    assert "| `rmw_zenoh` | jazzy | 24.04 | x86_64 | `verified` |" in table
    assert "| `rmw_zenoh` | jazzy | 24.04 | aarch64 | `untested` |" in table
    assert "| `zenoh-bridge-ros2dds` | humble | 22.04 | x86_64 | `unsupported` |" in table


def test_verified_entry_requires_evidence_ref() -> None:
    with pytest.raises(ValueError, match="D72 violation"):
        CompatibilityEntry(
            feature="mcap_recording",
            distro="jazzy",
            os_release="24.04",
            arch="x86_64",
            status="verified",
            evidence_ref="   ",
        )


def test_invalid_entry_fields_rejected() -> None:
    with pytest.raises(ValueError, match="feature must not be empty"):
        CompatibilityEntry(
            feature="",
            distro="jazzy",
            os_release="24.04",
            arch="x86_64",
            status="untested",
        )
    with pytest.raises(ValueError, match="invalid status"):
        CompatibilityEntry(
            feature="mcap_recording",
            distro="jazzy",
            os_release="24.04",
            arch="x86_64",
            status="supported",  # type: ignore[arg-type]
        )


def test_conflicting_entries_fail_closed() -> None:
    matrix = [
        CompatibilityEntry(
            feature="rmw_zenoh",
            distro="jazzy",
            os_release="24.04",
            arch="x86_64",
            status="verified",
            evidence_ref="ci:1",
        ),
        CompatibilityEntry(
            feature="rmw_zenoh",
            distro="jazzy",
            os_release="24.04",
            arch="x86_64",
            status="blocked",
            notes="regression found in ci:2",
        ),
    ]
    assert is_feature_supported(matrix, "rmw_zenoh", "jazzy", "x86_64") is False
    assert resolve_entry(matrix, "rmw_zenoh", "jazzy", "x86_64") is None
    summary = format_support_summary(matrix, "rmw_zenoh", "jazzy", "x86_64")
    assert "blocked" in summary
    assert "verified" not in summary


def test_arch_aliases_and_reference_combinations() -> None:
    assert normalize_arch("x86-64") == "x86_64"
    assert normalize_arch("amd64") == "x86_64"
    assert normalize_arch("arm64") == "aarch64"
    assert normalize_arch("x86_64") != normalize_arch("aarch64")
    assert len(REFERENCE_COMBINATIONS) == 4
    assert ("humble", "22.04", "x86_64") in REFERENCE_COMBINATIONS
    assert ("jazzy", "24.04", "x86_64") in REFERENCE_COMBINATIONS
    assert ("humble", "22.04", "aarch64") in REFERENCE_COMBINATIONS
    assert ("jazzy", "24.04", "aarch64") in REFERENCE_COMBINATIONS


def test_probe_compat_script_syntax_and_json_output() -> None:
    import shutil

    assert PROBE_SCRIPT.is_file()
    bash = shutil.which("bash")
    assert bash is not None
    syntax = subprocess.run(  # noqa: S603
        [bash, "-n", str(PROBE_SCRIPT)],
        capture_output=True,
        text=True,
        timeout=10.0,
        check=False,
    )
    assert syntax.returncode == 0, syntax.stderr

    proc = subprocess.run(  # noqa: S603
        [bash, str(PROBE_SCRIPT)],
        capture_output=True,
        text=True,
        timeout=15.0,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    report = json.loads(proc.stdout)

    required_keys = {
        "os_release",
        "arch",
        "ros_distro",
        "python_version",
        "apt_packages",
        "bwrap_userns_ok",
        "mcap_roundtrip_ok",
        "rosbags_version",
        "zenoh_bridge_status",
        "rmw_zenoh_status",
    }
    assert required_keys.issubset(report.keys())
    assert isinstance(report["os_release"], dict)
    assert isinstance(report["arch"], str) and report["arch"]
    assert isinstance(report["bwrap_userns_ok"], bool)

    apt = report["apt_packages"]
    for pkg in (
        "python3-websockets",
        "python3-cryptography",
        "bubblewrap",
        "zenoh-bridge-ros2dds",
        "ros-humble-rosbag2-storage-mcap",
        "ros-jazzy-rosbag2-storage-mcap",
        "ros-humble-rmw-zenoh-cpp",
        "ros-jazzy-rmw-zenoh-cpp",
    ):
        assert pkg in apt
        assert isinstance(apt[pkg]["installed"], bool)

    assert report["zenoh_bridge_status"]["status"] in {"available", "unavailable"}
    assert report["rmw_zenoh_status"]["status"] in {"available", "unavailable"}
    assert report["zenoh_bridge_status"] is not report["rmw_zenoh_status"]
