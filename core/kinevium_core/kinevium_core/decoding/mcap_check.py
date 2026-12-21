"""Runtime availability check for the MCAP rosbag2 storage plugin (D36, §10.1).

Strictly read-only inspection: never installs packages or runs privileged commands.
"""

from __future__ import annotations

import importlib
import os
import re
import shutil
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

HUMBLE_MCAP_INSTALL_CMD = "sudo apt install ros-humble-rosbag2-storage-mcap"
_DISTRO_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")

PluginSource = Literal["rosbag2_py", "ament_index", "dpkg", "none"]


def _sanitize_distro(distro: str | None) -> str:
    candidate = (distro if distro is not None else os.environ.get("ROS_DISTRO", "")).strip().lower()
    if candidate and _DISTRO_RE.fullmatch(candidate):
        return candidate
    return "unknown"


def mcap_package_name(distro: str) -> str:
    """Return the expected Debian package name for the MCAP rosbag2 storage plugin."""
    safe = _sanitize_distro(distro)
    return f"ros-{safe}-rosbag2-storage-mcap"


def mcap_install_command(distro: str) -> str | None:
    """Return the exact user-facing apt command for a known distro, or None."""
    safe = _sanitize_distro(distro)
    if safe == "unknown":
        return None
    if safe == "humble":
        return HUMBLE_MCAP_INSTALL_CMD
    return f"sudo apt install {mcap_package_name(safe)}"


@dataclass(frozen=True, slots=True)
class McapPluginStatus:
    """Result of probing whether rosbag2 MCAP recording storage is available."""

    available: bool
    distro: str
    package_name: str
    source: PluginSource
    refusal_reason: str | None
    install_command: str | None

    @property
    def recording_allowed(self) -> bool:
        """Recording in MCAP format is allowed only when the plugin is present."""
        return self.available


class McapUnavailableError(RuntimeError):
    """Raised when MCAP recording is refused because the storage plugin is missing."""

    def __init__(self, status: McapPluginStatus) -> None:
        super().__init__(status.refusal_reason or "MCAP rosbag2 storage plugin is unavailable")
        self.status = status


def _probe_rosbag2_py() -> bool:
    try:
        rosbag2_py = importlib.import_module("rosbag2_py")
    except Exception:
        return False

    get_writers = getattr(rosbag2_py, "get_registered_writers", None)
    if callable(get_writers):
        try:
            writers = get_writers()
            return "mcap" in writers
        except Exception:
            return False

    # Fallback check for older rosbag2_py APIs exposing StorageOptions without writer listing.
    return False


def _default_ament_prefixes(distro: str) -> list[Path]:
    prefixes: list[Path] = []
    env_val = os.environ.get("AMENT_PREFIX_PATH", "")
    for entry in env_val.split(os.pathsep):
        cleaned = entry.strip()
        if cleaned:
            prefixes.append(Path(cleaned))
    if distro != "unknown":
        ros_root = Path("/opt/ros") / distro
        if ros_root not in prefixes:
            prefixes.append(ros_root)
    return prefixes


def _probe_ament_index(prefixes: Sequence[Path]) -> bool:
    relative_markers = (
        Path("share/ament_index/resource_index/packages/rosbag2_storage_mcap"),
        Path(
            "share/ament_index/resource_index/rosbag2_storage__pluginlib__plugin/"
            "rosbag2_storage_mcap"
        ),
        Path("share/rosbag2_storage_mcap/plugin_description.xml"),
    )
    for prefix in prefixes:
        for marker in relative_markers:
            if (prefix / marker).is_file():
                return True
    return False


def _probe_dpkg(package_name: str) -> bool:
    dpkg_query = shutil.which("dpkg-query")
    if dpkg_query is None:
        return False
    try:
        proc = subprocess.run(  # noqa: S603
            [dpkg_query, "-W", "-f=${db:Status-Abbrev}", package_name],
            capture_output=True,
            text=True,
            timeout=5.0,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return proc.returncode == 0 and proc.stdout.strip().startswith("ii")


def check_mcap_plugin(
    distro: str | None = None,
    *,
    ament_prefixes: Sequence[Path] | None = None,
    query_rosbag2: bool = True,
    query_dpkg: bool = True,
) -> McapPluginStatus:
    """Safely check whether the MCAP rosbag2 storage plugin is installed.

    Never installs packages or falls back silently to SQLite.
    """
    safe_distro = _sanitize_distro(distro)
    pkg = mcap_package_name(safe_distro) if safe_distro != "unknown" else "rosbag2_storage_mcap"

    if query_rosbag2 and _probe_rosbag2_py():
        return McapPluginStatus(
            available=True,
            distro=safe_distro,
            package_name=pkg,
            source="rosbag2_py",
            refusal_reason=None,
            install_command=None,
        )

    prefixes = (
        list(ament_prefixes) if ament_prefixes is not None else _default_ament_prefixes(safe_distro)
    )
    if _probe_ament_index(prefixes):
        return McapPluginStatus(
            available=True,
            distro=safe_distro,
            package_name=pkg,
            source="ament_index",
            refusal_reason=None,
            install_command=None,
        )

    if query_dpkg and ament_prefixes is None and safe_distro != "unknown" and _probe_dpkg(pkg):
        return McapPluginStatus(
            available=True,
            distro=safe_distro,
            package_name=pkg,
            source="dpkg",
            refusal_reason=None,
            install_command=None,
        )

    install_cmd = mcap_install_command(safe_distro)
    if safe_distro == "humble":
        reason = (
            "MCAP rosbag2 storage plugin is missing for ROS 2 Humble. "
            "Recording is refused rather than silently switching format. "
            f"Install it with: {HUMBLE_MCAP_INSTALL_CMD}"
        )
    elif install_cmd is not None:
        reason = (
            f"MCAP rosbag2 storage plugin is missing for ROS 2 {safe_distro}. "
            "Recording is refused rather than silently switching format. "
            f"Install it with: {install_cmd}"
        )
    else:
        reason = (
            "MCAP rosbag2 storage plugin was not found and ROS_DISTRO is not set to a known "
            "distribution. Recording is refused rather than silently switching format."
        )

    return McapPluginStatus(
        available=False,
        distro=safe_distro,
        package_name=pkg,
        source="none",
        refusal_reason=reason,
        install_command=install_cmd,
    )


def ensure_mcap_recording_allowed(status: McapPluginStatus) -> None:
    """Raise :class:`McapUnavailableError` if MCAP recording is not permitted."""
    if not status.recording_allowed:
        raise McapUnavailableError(status)
