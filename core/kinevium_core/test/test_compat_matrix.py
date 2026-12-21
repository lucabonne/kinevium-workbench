"""Compatibility matrix tests (D72 regression scenario #6) and probe script checks."""

from __future__ import annotations

import json
import os
import re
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
    parse_matrix_markdown,
    resolve_entry,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
PROBE_SCRIPT = REPO_ROOT / "scripts" / "probe_compat.sh"
MATRIX_DOC = REPO_ROOT / "docs" / "compatibility" / "matrix.md"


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


def _load_doc_matrix() -> list[CompatibilityEntry]:
    entries = parse_matrix_markdown(MATRIX_DOC.read_text(encoding="utf-8"))
    assert entries, "no matrix rows parsed from docs/compatibility/matrix.md"
    return entries


def _evidence_target(evidence: str) -> tuple[str | None, str, str]:
    """Return (distro, os, arch) named by an evidence reference, failing if undeterminable."""
    job = re.search(r"job \d+ \"core \((humble|jazzy), ubuntu-(\d\d\.\d\d)(-arm)?\)\"", evidence)
    if job:
        return job.group(1), job.group(2), "aarch64" if job.group(3) else "x86_64"
    local = re.search(
        r"^local @[0-9a-f]{7,40} .*\bUbuntu (\d\d\.\d\d)\S* (x86_64|aarch64)\b", evidence
    )
    if local:
        return None, local.group(1), local.group(2)
    raise AssertionError(f"evidence does not identify a CI job or local host tuple: {evidence!r}")


def test_matrix_doc_verified_rows_have_real_evidence() -> None:
    """D72: no row is verified without an evidence reference (CI run+job+sha, or local sha)."""
    for entry in _load_doc_matrix():
        if entry.status != "verified":
            assert not entry.evidence_ref, f"non-verified row carries evidence: {entry}"
            continue
        ref = entry.evidence_ref
        assert re.search(r"@[0-9a-f]{7,40}\b", ref), f"verified row lacks commit SHA: {entry}"
        assert re.search(r"ci run \d{6,} · job \d{6,}|^local @", ref), (
            f"verified row lacks CI run/job or local reference: {entry}"
        )


def test_matrix_doc_has_exactly_one_row_per_reference_tuple() -> None:
    """Each feature is listed for all four reference tuples, once; nothing is implied."""
    entries = _load_doc_matrix()
    by_feature: dict[str, list[tuple[str, str, str]]] = {}
    for entry in entries:
        by_feature.setdefault(entry.feature, []).append(
            (entry.distro, entry.os_release, normalize_arch(entry.arch))
        )
    for feature, tuples in by_feature.items():
        assert sorted(tuples) == sorted(REFERENCE_COMBINATIONS), (
            f"{feature}: rows {sorted(tuples)} != reference tuples"
        )
    zenoh = [f for f in by_feature if "zenoh" in f]
    assert any(f.startswith("zenoh-bridge-ros2dds") for f in zenoh)
    assert any(f.startswith("rmw_zenoh") for f in zenoh)


def test_matrix_doc_no_extrapolation_across_arch_or_distro() -> None:
    """D72 scenario 6 against the real matrix: evidence only supports its own exact tuple."""
    entries = _load_doc_matrix()
    for entry in entries:
        if entry.status != "verified":
            continue
        distro, os_release, arch = _evidence_target(entry.evidence_ref)
        assert os_release == entry.os_release, f"evidence OS differs from row: {entry}"
        assert arch == normalize_arch(entry.arch), f"evidence arch differs from row: {entry}"
        if distro is not None:
            assert distro == entry.distro, f"evidence distro differs from row: {entry}"

    # A verified tuple must never make a sibling tuple (other arch / other distro) supported.
    for entry in entries:
        if entry.status != "verified":
            continue
        for distro, os_release, arch in REFERENCE_COMBINATIONS:
            sibling = resolve_entry(entries, entry.feature, distro, arch)
            assert sibling is not None and sibling.os_release == os_release
            supported = is_feature_supported(entries, entry.feature, distro, arch)
            assert supported == (sibling.status == "verified")

    # A feature verified on only one architecture is unsupported on the other (scenario 6).
    for feature in {e.feature for e in entries}:
        for distro, _os, arch in REFERENCE_COMBINATIONS:
            other = "aarch64" if arch == "x86_64" else "x86_64"
            if is_feature_supported(entries, feature, distro, arch) and not any(
                e.feature == feature
                and e.distro == distro
                and normalize_arch(e.arch) == other
                and e.status == "verified"
                for e in entries
            ):
                assert not is_feature_supported(entries, feature, distro, other)


def test_parse_matrix_markdown_rejects_verified_without_evidence() -> None:
    bad = (
        "| Feature | Distro | OS | Arch | Status | Evidence | Notes |\n"
        "| --- | --- | --- | --- | --- | --- | --- |\n"
        "| `x` | jazzy | 24.04 | aarch64 | `verified` | — | — |\n"
    )
    with pytest.raises(ValueError, match="D72 violation"):
        parse_matrix_markdown(bad)


def _has_rosbag2_py() -> bool:
    try:
        import rosbag2_py  # noqa: F401
    except Exception:
        return False
    return True


def _run_probe(env_overrides: dict[str, str]) -> subprocess.CompletedProcess[str]:
    import shutil

    bash = shutil.which("bash")
    assert bash is not None
    env = {k: v for k, v in os.environ.items() if k not in {"CI", "ROS_DISTRO"}}
    env.pop("KINEVIUM_REQUIRE_MCAP", None)
    env.pop("KINEVIUM_PROBE_ECHO_STDERR", None)
    env.update(env_overrides)
    return subprocess.run(  # noqa: S603
        [bash, str(PROBE_SCRIPT)],
        capture_output=True,
        text=True,
        timeout=30.0,
        check=False,
        env=env,
    )


@pytest.mark.skipif(_has_rosbag2_py(), reason="rosbag2_py present; MCAP failure not simulable")
def test_probe_fails_when_mcap_required_but_unavailable() -> None:
    strict = _run_probe({"CI": "true", "ROS_DISTRO": "jazzy"})
    assert strict.returncode == 2, strict.stderr
    assert "MCAP write/read-back required" in strict.stderr
    assert json.loads(strict.stdout)["mcap_roundtrip_ok"] is not True
    # The report is echoed to stderr so it lands in CI job logs even when stdout is redirected.
    assert '"mcap_roundtrip_status"' in strict.stderr

    forced = _run_probe({"KINEVIUM_REQUIRE_MCAP": "1", "ROS_DISTRO": "humble"})
    assert forced.returncode == 2

    lenient = _run_probe({"CI": "true", "ROS_DISTRO": "jazzy", "KINEVIUM_REQUIRE_MCAP": "0"})
    assert lenient.returncode == 0
    no_ros = _run_probe({"CI": "true"})
    assert no_ros.returncode == 0
    local = _run_probe({"ROS_DISTRO": "jazzy"})
    assert local.returncode == 0
