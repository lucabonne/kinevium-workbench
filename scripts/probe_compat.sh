#!/usr/bin/env bash
# Read-only host compatibility probe for KINEVIUM (D30, D35, D36, D72).
# Emits a structured JSON report on stdout. Never installs packages.
# Runs an isolated temp-dir MCAP write/read-back smoke test only when ROS 2
# and the MCAP rosbag2 storage plugin are already installed.
#
# MCAP strictness (D36, D72): when ROS_DISTRO is set (a ROS-sourced environment),
# the MCAP write/read-back MUST succeed or the script exits 2 after printing the
# report. Default is strict when CI=true (GitHub Actions) and lenient otherwise.
# Override with KINEVIUM_REQUIRE_MCAP=1 (force strict) or =0 (force lenient).
# When strict, the JSON report is also echoed to stderr so it lands in CI job
# logs even if stdout is redirected to an artifact file (disable with
# KINEVIUM_PROBE_ECHO_STDERR=0).

set -euo pipefail

python3 - <<'PY'
from __future__ import annotations

import datetime as dt
import importlib
import importlib.metadata
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

_DISTRO_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")


def _read_os_release() -> dict[str, str]:
    result: dict[str, str] = {}
    path = Path("/etc/os-release")
    if not path.is_file():
        return result
    for raw_line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        result[key.lower()] = value.strip().strip('"')
    return {
        "id": result.get("id", "unknown"),
        "version_id": result.get("version_id", "unknown"),
        "version_codename": result.get("version_codename", "unknown"),
        "pretty_name": result.get("pretty_name", "unknown"),
    }


def _safe_distro(value: str | None) -> str | None:
    if not value:
        return None
    cleaned = value.strip().lower()
    return cleaned if _DISTRO_RE.fullmatch(cleaned) else None


def _detect_ros_installations() -> list[str]:
    opt_ros = Path("/opt/ros")
    if not opt_ros.is_dir():
        return []
    found: list[str] = []
    for child in sorted(opt_ros.iterdir()):
        if child.is_dir() and _safe_distro(child.name) is not None:
            found.append(child.name)
    return found


def _dpkg_status(package_name: str) -> dict[str, Any]:
    dpkg_query = shutil.which("dpkg-query")
    if dpkg_query is None:
        return {"installed": False, "version": None, "status": "dpkg_unavailable"}
    try:
        proc = subprocess.run(
            [dpkg_query, "-W", "-f=${db:Status-Abbrev}\t${Version}", package_name],
            capture_output=True,
            text=True,
            timeout=5.0,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return {"installed": False, "version": None, "status": f"probe_error:{type(exc).__name__}"}
    if proc.returncode != 0:
        return {"installed": False, "version": None, "status": "not_installed"}
    parts = proc.stdout.strip().split("\t", 1)
    abbrev = parts[0].strip() if parts else ""
    version = parts[1].strip() if len(parts) > 1 and parts[1].strip() else None
    installed = abbrev.startswith("ii")
    return {
        "installed": installed,
        "version": version if installed else None,
        "status": "installed" if installed else f"dpkg:{abbrev or 'unknown'}",
    }


def _probe_bwrap_userns() -> tuple[bool, str]:
    bwrap = shutil.which("bwrap")
    if bwrap is None:
        return False, "bwrap binary not found"
    try:
        proc = subprocess.run(
            [bwrap, "--ro-bind", "/", "/", "--unshare-user", "--", "/bin/true"],
            capture_output=True,
            text=True,
            timeout=5.0,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return False, f"bwrap probe failed: {exc}"
    if proc.returncode == 0:
        return True, "ok"
    stderr = (proc.stderr or proc.stdout).strip()
    return False, stderr or f"exit code {proc.returncode}"


def _probe_rosbags() -> tuple[str | None, str | None]:
    try:
        meta = importlib.metadata.metadata("rosbags")
    except importlib.metadata.PackageNotFoundError:
        return None, None
    version = meta.get("Version")
    license_expr = meta.get("License-Expression") or meta.get("License")
    return version, license_expr


def _has_ament_package(package_name: str, ros_distro: str | None) -> bool:
    prefixes: list[Path] = []
    env_val = os.environ.get("AMENT_PREFIX_PATH", "")
    for item in env_val.split(os.pathsep):
        cleaned = item.strip()
        if cleaned:
            prefixes.append(Path(cleaned))
    if ros_distro:
        ros_path = Path("/opt/ros") / ros_distro
        if ros_path not in prefixes:
            prefixes.append(ros_path)
    marker = Path("share/ament_index/resource_index/packages") / package_name
    return any((prefix / marker).is_file() for prefix in prefixes)


def _probe_zenoh_bridge(
    apt_packages: dict[str, dict[str, Any]],
    ros_distro: str | None,
    arch: str,
) -> dict[str, Any]:
    apt_info = apt_packages.get("zenoh-bridge-ros2dds", {})
    binary = shutil.which("zenoh-bridge-ros2dds")
    if apt_info.get("installed"):
        return {
            "status": "available",
            "source": "apt",
            "version": apt_info.get("version"),
            "binary_path": binary,
            "distro": ros_distro,
            "arch": arch,
            "notes": "installed via apt; end-to-end ROS 2 lossy-link behavior requires separate CI/hardware validation",
        }
    if binary is not None:
        return {
            "status": "available",
            "source": "path",
            "version": None,
            "binary_path": binary,
            "distro": ros_distro,
            "arch": arch,
            "notes": "found on PATH (not managed by apt); version/behavior unverified",
        }
    return {
        "status": "unavailable",
        "source": "none",
        "version": None,
        "binary_path": None,
        "distro": ros_distro,
        "arch": arch,
        "notes": "neither apt package zenoh-bridge-ros2dds nor binary on PATH found",
    }


def _probe_rmw_zenoh(
    apt_packages: dict[str, dict[str, Any]],
    ros_distro: str | None,
    arch: str,
) -> dict[str, Any]:
    pkg_name = f"ros-{ros_distro}-rmw-zenoh-cpp" if ros_distro else None
    apt_info = apt_packages.get(pkg_name, {}) if pkg_name else {}
    if apt_info.get("installed"):
        return {
            "status": "available",
            "source": "apt",
            "package": pkg_name,
            "version": apt_info.get("version"),
            "distro": ros_distro,
            "arch": arch,
            "notes": "installed via apt; end-to-end ROS 2 behavior requires separate CI/hardware validation",
        }
    if _has_ament_package("rmw_zenoh_cpp", ros_distro):
        return {
            "status": "available",
            "source": "ament_index",
            "package": pkg_name or "rmw_zenoh_cpp",
            "version": None,
            "distro": ros_distro,
            "arch": arch,
            "notes": "discovered in ament index; version/behavior unverified",
        }
    return {
        "status": "unavailable",
        "source": "none",
        "package": pkg_name,
        "version": None,
        "distro": ros_distro,
        "arch": arch,
        "notes": (
            f"package {pkg_name} not installed"
            if pkg_name
            else "ROS_DISTRO unset; rmw_zenoh_cpp not found in ament index"
        ),
    }


def _make_topic_metadata(rosbag2_py: Any) -> Any:
    """Build TopicMetadata portably across rosbag2_py generations.

    Jazzy (and newer) require an ``id`` argument; Humble's binding has no ``id``
    and rejects it with TypeError. Optional arguments (offered_qos_profiles,
    type_description_hash) are left at their defaults, whose type differs
    between distros (str on Humble, list on Jazzy).
    """
    kwargs: dict[str, Any] = {
        "name": "/kinevium_probe",
        "type": "std_msgs/msg/String",
        "serialization_format": "cdr",
    }
    try:
        return rosbag2_py.TopicMetadata(id=0, **kwargs)
    except TypeError:
        return rosbag2_py.TopicMetadata(**kwargs)


def _probe_mcap_roundtrip(
    apt_packages: dict[str, dict[str, Any]],
    ros_distro: str | None,
) -> tuple[bool | None, str, str]:
    ros2_bin = shutil.which("ros2")
    mcap_pkg = f"ros-{ros_distro}-rosbag2-storage-mcap" if ros_distro else None
    mcap_apt_ok = bool(apt_packages.get(mcap_pkg, {}).get("installed")) if mcap_pkg else False
    mcap_ament_ok = _has_ament_package("rosbag2_storage_mcap", ros_distro)

    try:
        rosbag2_py = importlib.import_module("rosbag2_py")
    except Exception:
        rosbag2_py = None

    if rosbag2_py is not None:
        get_writers = getattr(rosbag2_py, "get_registered_writers", None)
        writers = list(get_writers()) if callable(get_writers) else []
        if writers and "mcap" not in writers:
            return (
                False,
                "failed",
                f"rosbag2_py imported but 'mcap' not in registered writers: {writers}",
            )
        try:
            with tempfile.TemporaryDirectory(prefix="kinevium_mcap_probe_") as tmpdir:
                bag_dir = str(Path(tmpdir) / "probe_bag")
                storage_options = rosbag2_py.StorageOptions(uri=bag_dir, storage_id="mcap")
                converter_options = rosbag2_py.ConverterOptions(
                    input_serialization_format="cdr",
                    output_serialization_format="cdr",
                )
                writer = rosbag2_py.SequentialWriter()
                writer.open(storage_options, converter_options)
                topic_meta = _make_topic_metadata(rosbag2_py)
                writer.create_topic(topic_meta)
                # Minimal CDR encapsulation (little-endian) + uint32 length=3 + "ok\0"
                sample_cdr = b"\x00\x01\x00\x00\x03\x00\x00\x00ok\x00"
                writer.write("/kinevium_probe", sample_cdr, 1_000_000_000)
                del writer

                reader = rosbag2_py.SequentialReader()
                reader.open(storage_options, converter_options)
                if not reader.has_next():
                    return False, "failed", "MCAP write succeeded but read-back returned 0 messages"
                topic_name, data, _ts = reader.read_next()
                if topic_name != "/kinevium_probe" or bytes(data) != sample_cdr:
                    return False, "failed", "MCAP read-back payload mismatch"
                return True, "verified", "rosbag2_py MCAP write/read-back succeeded"
        except Exception as exc:
            return False, "failed", f"rosbag2_py MCAP smoke test raised {type(exc).__name__}: {exc}"

    if ros2_bin is None:
        return None, "untested", "ros2 and rosbag2_py are not installed"
    if not (mcap_apt_ok or mcap_ament_ok):
        hint = f" (install with: sudo apt install {mcap_pkg})" if mcap_pkg else ""
        return None, "untested", f"MCAP storage plugin not detected{hint}"
    return None, "untested", "ros2 found but rosbag2_py unavailable in current Python interpreter"


def _git_commit() -> str | None:
    git_bin = shutil.which("git")
    if git_bin is None:
        return None
    try:
        proc = subprocess.run(
            [git_bin, "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            timeout=5.0,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return proc.stdout.strip() if proc.returncode == 0 and proc.stdout.strip() else None


def _require_mcap() -> bool:
    explicit = os.environ.get("KINEVIUM_REQUIRE_MCAP")
    if explicit is not None:
        return explicit.strip().lower() in {"1", "true", "yes"}
    return os.environ.get("CI", "").strip().lower() == "true"


def main() -> int:
    os_release = _read_os_release()
    arch = platform.machine() or os.uname().machine
    ros_distro = _safe_distro(os.environ.get("ROS_DISTRO"))
    ros_installs = _detect_ros_installations()

    package_names = [
        "python3-websockets",
        "python3-cryptography",
        "bubblewrap",
        "zenoh-bridge-ros2dds",
        "ros-humble-rosbag2-storage-mcap",
        "ros-jazzy-rosbag2-storage-mcap",
        "ros-humble-rmw-zenoh-cpp",
        "ros-jazzy-rmw-zenoh-cpp",
    ]
    if ros_distro:
        for suffix in ("rosbag2-storage-mcap", "rmw-zenoh-cpp"):
            dynamic_pkg = f"ros-{ros_distro}-{suffix}"
            if dynamic_pkg not in package_names:
                package_names.append(dynamic_pkg)

    apt_packages = {name: _dpkg_status(name) for name in package_names}
    bwrap_ok, bwrap_detail = _probe_bwrap_userns()
    rosbags_version, rosbags_license = _probe_rosbags()
    mcap_ok, mcap_status, mcap_detail = _probe_mcap_roundtrip(apt_packages, ros_distro)

    report: dict[str, Any] = {
        "recorded_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "git_commit": _git_commit(),
        "os_release": os_release,
        "arch": arch,
        "ros_distro": ros_distro,
        "ros_installations_found": ros_installs,
        "python_version": sys.version.split()[0],
        "apt_packages": apt_packages,
        "bwrap_userns_ok": bwrap_ok,
        "bwrap_detail": bwrap_detail,
        "mcap_roundtrip_ok": mcap_ok,
        "mcap_roundtrip_status": mcap_status,
        "mcap_roundtrip_detail": mcap_detail,
        "rosbags_version": rosbags_version,
        "rosbags_license": rosbags_license,
        "zenoh_bridge_status": _probe_zenoh_bridge(apt_packages, ros_distro, arch),
        "rmw_zenoh_status": _probe_rmw_zenoh(apt_packages, ros_distro, arch),
    }
    rendered = json.dumps(report, indent=2, sort_keys=False)
    sys.stdout.write(rendered + "\n")

    require_mcap = _require_mcap()
    if os.environ.get("KINEVIUM_PROBE_ECHO_STDERR", "1" if require_mcap else "0") == "1":
        sys.stderr.write(rendered + "\n")

    if require_mcap and ros_distro and mcap_ok is not True:
        sys.stderr.write(
            f"probe_compat: MCAP write/read-back required for ROS_DISTRO={ros_distro} "
            f"but status={mcap_status!r}: {mcap_detail}\n"
        )
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
PY
