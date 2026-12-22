"""Deny-by-default bubblewrap (``bwrap``) sandbox builder, prober, and runner.

Design notes (see ``docs/design.md`` §5.1.2, §5.4, §17.2, D33):
- Never mounts ``/``, ``/home``, ``/root``, ``/etc``, ``/var``, or ``/tmp`` directly.
- Grants only explicitly listed read-only runtime mounts and user-granted paths.
- Uses ``--unshare-all`` (without ``--share-net``), ``--die-with-parent``,
  ``--new-session``, ``--clearenv``, ``--dev /dev``, ``--proc /proc``, and a
  private ``--tmpfs /tmp`` (sized with ``--size`` when supported by host ``bwrap``).
- Remounts ``/`` and ``/dev`` (including ``/dev/shm``) read-only, so ``/tmp`` is the
  only writable scratch. ``/dev`` holds just what ``bwrap --dev`` creates: ``null``,
  ``zero``, ``full``, ``random``, ``urandom``, ``tty``, ``pts``/``ptmx``, ``shm`` and
  the ``fd``/``std*``/``core`` symlinks into ``/proc``.
- Fails closed with :class:`SandboxUnavailableError` whenever ``bwrap`` is missing
  or namespace isolation cannot be verified. Never falls back to unsandboxed execution.
- Validates a ``(path, st_dev, st_ino)`` snapshot right before spawning ``bwrap``.
  Note: this closes the Python build-to-spawn TOCTOU window; eliminating the residual
  spawn-to-mount kernel window requires ``O_NOFOLLOW`` descriptors with ``--ro-bind-fd``,
  which is outside this Phase 0 argv-based prototype.

Host prerequisites:
- Ubuntu 24.04 sets ``kernel.apparmor_restrict_unprivileged_userns=1``, which blocks
  unprivileged user namespaces and therefore ``bwrap``. Rather than disabling the sysctl
  globally, install a narrowly scoped AppArmor profile granting ``userns`` to
  ``/usr/bin/bwrap`` only, e.g. ``/etc/apparmor.d/bwrap``::

      abi <abi/4.0>,
      include <tunables/global>
      profile bwrap /usr/bin/bwrap flags=(unconfined) {
        userns,
        include if exists <local/bwrap>
      }

  then load it with ``sudo apparmor_parser -r /etc/apparmor.d/bwrap``. Without it the probe
  reports the sandbox unavailable and every sandboxed operation fails closed.
- Ubuntu 22.04 ships bubblewrap 0.6.1, which lacks ``--disable-userns``. The probe records
  this in :attr:`BwrapProbeResult.supports_disable_userns`; on such hosts code running
  inside the sandbox can still create nested user namespaces (limitation, no seccomp
  filter is added in Phase 0). Network, filesystem and PID isolation still apply.
"""

from __future__ import annotations

import contextlib
import json
import math
import os
import re
import resource
import selectors
import shutil
import signal
import stat
import subprocess
import time
from collections.abc import Callable, Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# Exact paths that must never be bound into the sandbox as a whole.
FORBIDDEN_EXACT_ROOTS: frozenset[Path] = frozenset(
    {
        Path("/"),
        Path("/home"),
        Path("/root"),
        Path("/etc"),
        Path("/etc/shadow"),
        Path("/etc/gshadow"),
        Path("/etc/sudoers"),
        Path("/etc/sudoers.d"),
        Path("/etc/ssl/private"),
        Path("/proc"),
        Path("/sys"),
        Path("/dev"),
        Path("/boot"),
        Path("/run"),
        Path("/var"),
        Path("/var/run"),
        Path("/var/log"),
        Path("/var/lib/docker"),
        Path("/tmp"),  # noqa: S108 - forbidden host /tmp mount path
    }
)

# Mount destinations managed by bwrap itself that granted paths must not shadow.
_PROTECTED_SANDBOX_TARGETS: frozenset[Path] = frozenset(
    {
        Path("/"),
        Path("/dev"),
        Path("/proc"),
        Path("/sys"),
        Path("/tmp"),  # noqa: S108 - private per-sandbox tmpfs mountpoint
        Path("/usr"),
        Path("/bin"),
        Path("/sbin"),
        Path("/lib"),
        Path("/lib64"),
    }
)

# Directory/file names that indicate credential or secret stores.
_SENSITIVE_COMPONENTS: frozenset[str] = frozenset(
    {
        ".ssh",
        ".gnupg",
        ".aws",
        ".kube",
        ".docker",
        ".azure",
        ".pki",
        ".netrc",
        ".git-credentials",
        ".npmrc",
        ".pypirc",
        "id_rsa",
        "id_dsa",
        "id_ecdsa",
        "id_ed25519",
        "shadow",
        "gshadow",
        "sudoers",
        "sudoers.d",
        "docker.sock",
    }
)

# Multi-segment relative subsequences denoting sensitive directories.
_SENSITIVE_SUBSEQUENCES: tuple[tuple[str, ...], ...] = (
    (".local", "share", "kinevium"),
    (".config", "gcloud"),
    ("etc", "ssl", "private"),
)

_SENSITIVE_SUFFIXES: tuple[str, ...] = (".pem", ".key", ".p12", ".pfx", ".kdbx")

# Environment variable names allowed inside the sandbox.
ALLOWED_ENV_KEYS: frozenset[str] = frozenset(
    {
        "PATH",
        "LANG",
        "LC_ALL",
        "LC_CTYPE",
        "PYTHONPATH",
        "PYTHONNOUSERSITE",
        "PYTHONDONTWRITEBYTECODE",
        "AMENT_PREFIX_PATH",
        "COLCON_PREFIX_PATH",
        "CMAKE_PREFIX_PATH",
        "ROS_DISTRO",
        "ROS_VERSION",
        "ROS_PYTHON_VERSION",
        "TMPDIR",
    }
)

_ENV_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_SECRET_ENV_RE = re.compile(
    r"(TOKEN|KEY|SECRET|PASSWORD|PASSWD|CREDENTIAL|AUTH|COOKIE|PRIVATE|APIKEY)",
    re.IGNORECASE,
)

_APPARMOR_USERNS_SYSCTL = Path("/proc/sys/kernel/apparmor_restrict_unprivileged_userns")
_DEFAULT_ENV: dict[str, str] = {
    "PATH": "/usr/bin:/bin",
    "LANG": "C.UTF-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONNOUSERSITE": "1",
}
_MINIMAL_PROBE_ENV: dict[str, str] = {
    "PATH": "/usr/bin:/bin",
    "LC_ALL": "C",
}
_STDIO_READ_CHUNK = 65_536

# Bounds for scanning a granted directory; beyond them the grant must be narrower.
_MAX_SCANNED_ENTRIES = 20_000
_MAX_HIDDEN_PATHS = 512
_PROBE_TIMEOUT_S = 5.0


class SandboxError(Exception):
    """Base error for sandbox policy, availability, and runtime failures."""


class SandboxUnavailableError(SandboxError):
    """Raised when ``bwrap`` is missing or required isolation cannot be verified."""


class SandboxPolicyError(SandboxError):
    """Raised when a policy, path, environment, snapshot, or JSON contract is violated."""


class SandboxTimeoutError(SandboxError):
    """Raised when a sandboxed command exceeds ``policy.timeout_s``."""


class SandboxOutputLimitError(SandboxError):
    """Raised when combined stdout/stderr exceeds ``policy.max_output_bytes``."""


@dataclass(frozen=True)
class BwrapProbeResult:
    """Result of probing ``bwrap`` availability and real namespace isolation."""

    available: bool
    reason: str
    bwrap_path: str | None = None
    bwrap_version: str | None = None
    apparmor_restrict_unprivileged_userns: int | None = None
    supports_tmpfs_size: bool = False
    supports_disable_userns: bool = False


@dataclass(frozen=True)
class SandboxResult:
    """Captured bounded output from a completed sandboxed execution."""

    returncode: int
    stdout: bytes
    stderr: bytes
    bwrap_version: str | None = None


def default_runtime_ro_mounts() -> tuple[Path, ...]:
    """Return minimal existing system runtime paths for the current Linux host."""
    candidates = (
        Path("/usr"),
        Path("/lib"),
        Path("/lib64"),
        Path("/bin"),
        Path("/sbin"),
    )
    return tuple(path for path in candidates if path.exists() or path.is_symlink())


@dataclass(frozen=True)
class SandboxPolicy:
    """Deny-by-default sandbox policy for executing an explicit evaluator command."""

    runtime_ro_mounts: tuple[Path, ...] = field(default_factory=default_runtime_ro_mounts)
    granted_ro_paths: tuple[Path, ...] = ()
    allowed_roots: tuple[Path, ...] | None = None
    working_dir: Path | None = None
    writable_tmpfs_bytes: int = 16 * 1024 * 1024
    env_allowlist: Mapping[str, str] = field(default_factory=lambda: dict(_DEFAULT_ENV))
    timeout_s: float = 10.0
    max_output_bytes: int = 1_048_576
    memory_limit_bytes: int | None = 512 * 1024 * 1024
    cpu_limit_s: int | None = 10
    nofile_limit: int | None = 64
    allow_hardlinks: bool = False
    # Called with every granted path and every entry below a granted directory. Excluded
    # granted paths are refused; excluded entries are hidden inside the sandbox.
    is_excluded: Callable[[Path], bool] | None = None


def _is_positive_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _contains_sensitive_subsequence(parts: tuple[str, ...]) -> bool:
    lowered = tuple(part.lower() for part in parts)
    for seq in _SENSITIVE_SUBSEQUENCES:
        width = len(seq)
        for idx in range(len(lowered) - width + 1):
            if lowered[idx : idx + width] == seq:
                return True
    return False


def _is_sensitive_path(path: Path) -> bool:
    parts = path.parts
    if _contains_sensitive_subsequence(parts):
        return True
    for part in parts:
        lower = part.lower()
        if lower in _SENSITIVE_COMPONENTS:
            return True
        if lower == ".env" or lower.startswith(".env."):
            return True
        if lower.startswith(("id_rsa", "id_dsa", "id_ecdsa", "id_ed25519")):
            return True
        if lower.endswith(_SENSITIVE_SUFFIXES):
            return True
    return False


def _host_home_dirs() -> frozenset[Path]:
    homes: set[Path] = set()
    try:
        raw_home = Path.home()
        homes.add(raw_home)
        homes.add(raw_home.resolve(strict=False))
    except RuntimeError:
        pass
    return frozenset(homes)


def _is_user_home_root(path: Path) -> bool:
    if path in _host_home_dirs():
        return True
    parts = path.parts
    # Reject /home/<user> directly while allowing explicitly granted subpaths below it.
    return len(parts) == 3 and parts[0] == "/" and parts[1] == "home"


def _validate_raw_path(raw: Path, *, label: str) -> None:
    text = str(raw)
    if not text or "\x00" in text:
        raise SandboxPolicyError(f"{label} path must be non-empty and contain no NUL bytes")
    if not raw.is_absolute():
        raise SandboxPolicyError(f"{label} path must be absolute: {raw}")
    if ".." in raw.parts:
        raise SandboxPolicyError(f"{label} path must not contain '..' traversal: {raw}")


def _validate_limits_and_env(policy: SandboxPolicy) -> list[tuple[str, str]]:
    if not _is_positive_int(policy.writable_tmpfs_bytes):
        raise SandboxPolicyError("writable_tmpfs_bytes must be a positive integer")
    if (
        isinstance(policy.timeout_s, bool)
        or not isinstance(policy.timeout_s, (int, float))
        or not math.isfinite(policy.timeout_s)
        or policy.timeout_s <= 0
    ):
        raise SandboxPolicyError("timeout_s must be a finite positive number")
    if not _is_positive_int(policy.max_output_bytes):
        raise SandboxPolicyError("max_output_bytes must be a positive integer")
    if policy.memory_limit_bytes is not None and not _is_positive_int(policy.memory_limit_bytes):
        raise SandboxPolicyError("memory_limit_bytes must be a positive integer or None")
    if policy.cpu_limit_s is not None and not _is_positive_int(policy.cpu_limit_s):
        raise SandboxPolicyError("cpu_limit_s must be a positive integer or None")
    if policy.nofile_limit is not None and (
        not _is_positive_int(policy.nofile_limit) or policy.nofile_limit < 16
    ):
        raise SandboxPolicyError("nofile_limit must be an integer >= 16 or None")

    validated_env: list[tuple[str, str]] = []
    for key, value in sorted(policy.env_allowlist.items()):
        if not isinstance(key, str) or not isinstance(value, str):
            raise SandboxPolicyError("env_allowlist keys and values must be strings")
        if "\x00" in key or "\x00" in value:
            raise SandboxPolicyError(f"Environment variable contains NUL byte: {key!r}")
        if not _ENV_NAME_RE.match(key):
            raise SandboxPolicyError(f"Invalid environment variable name: {key!r}")
        if _SECRET_ENV_RE.search(key):
            raise SandboxPolicyError(f"Secret-like environment variable rejected: {key}")
        if key not in ALLOWED_ENV_KEYS:
            raise SandboxPolicyError(f"Environment variable not in allowlist: {key}")
        validated_env.append((key, value))
    return validated_env


def _validate_command(command: Sequence[str]) -> list[str]:
    if not command or isinstance(command, (str, bytes)):
        raise SandboxPolicyError("command must be a non-empty sequence of strings")
    validated: list[str] = []
    for idx, arg in enumerate(command):
        if not isinstance(arg, str) or "\x00" in arg:
            raise SandboxPolicyError(f"command[{idx}] must be a string without NUL bytes")
        if idx == 0 and not arg:
            raise SandboxPolicyError("command[0] must not be empty")
        validated.append(arg)
    return validated


def _resolve_allowed_roots(allowed_roots: tuple[Path, ...] | None) -> tuple[Path, ...] | None:
    if allowed_roots is None:
        return None
    if not allowed_roots:
        raise SandboxPolicyError("allowed_roots must be non-empty when provided")
    resolved_roots: list[Path] = []
    for root in allowed_roots:
        _validate_raw_path(root, label="allowed_root")
        try:
            resolved = root.resolve(strict=True)
        except OSError as exc:
            raise SandboxPolicyError(f"allowed_root cannot be resolved: {root}") from exc
        if resolved in FORBIDDEN_EXACT_ROOTS or _is_user_home_root(resolved):
            raise SandboxPolicyError(f"Forbidden allowed_root: {resolved}")
        if _is_sensitive_path(root) or _is_sensitive_path(resolved):
            raise SandboxPolicyError(f"Sensitive allowed_root rejected: {root}")
        resolved_roots.append(resolved)
    return tuple(resolved_roots)


def _check_not_forbidden_root(path: Path, *, label: str) -> None:
    if path in FORBIDDEN_EXACT_ROOTS or _is_user_home_root(path):
        raise SandboxPolicyError(f"Forbidden {label} mount path: {path}")
    for sensitive_prefix in (
        Path("/etc/shadow"),
        Path("/etc/gshadow"),
        Path("/etc/sudoers.d"),
        Path("/etc/ssl/private"),
        Path("/var/lib/docker"),
    ):
        if path == sensitive_prefix or path.is_relative_to(sensitive_prefix):
            raise SandboxPolicyError(f"Sensitive {label} path rejected: {path}")


def _validate_runtime_mounts(
    runtime_ro_mounts: tuple[Path, ...],
) -> tuple[list[Path], list[tuple[Path, str]], list[tuple[Path, int, int]]]:
    ro_dirs: list[Path] = []
    symlinks: list[tuple[Path, str]] = []
    snapshot: list[tuple[Path, int, int]] = []
    seen: set[Path] = set()

    for raw in runtime_ro_mounts:
        _validate_raw_path(raw, label="runtime")
        _check_not_forbidden_root(raw, label="runtime")
        if _is_sensitive_path(raw):
            raise SandboxPolicyError(f"Sensitive runtime path rejected: {raw}")
        if raw.parts[:2] in {("/", "home"), ("/", "root")}:
            raise SandboxPolicyError(f"Runtime mount under user directory rejected: {raw}")

        try:
            lstat_info = os.stat(raw, follow_symlinks=False)
        except OSError as exc:
            raise SandboxPolicyError(f"Runtime mount does not exist: {raw}") from exc

        if stat.S_ISLNK(lstat_info.st_mode):
            try:
                link_target = os.readlink(raw)
                resolved_target = raw.resolve(strict=True)
            except OSError as exc:
                raise SandboxPolicyError(f"Unresolvable runtime symlink: {raw}") from exc
            if "\x00" in link_target:
                raise SandboxPolicyError(f"Runtime symlink target contains NUL byte: {raw}")
            _check_not_forbidden_root(resolved_target, label="runtime symlink target")
            if _is_sensitive_path(resolved_target):
                raise SandboxPolicyError(f"Sensitive runtime symlink target rejected: {raw}")
            if raw not in seen:
                seen.add(raw)
                symlinks.append((raw, link_target))
                snapshot.append((raw, lstat_info.st_dev, lstat_info.st_ino))
            continue

        try:
            resolved = raw.resolve(strict=True)
        except OSError as exc:
            raise SandboxPolicyError(f"Runtime mount cannot be resolved: {raw}") from exc
        _check_not_forbidden_root(resolved, label="runtime")
        if _is_sensitive_path(resolved):
            raise SandboxPolicyError(f"Sensitive runtime path rejected: {resolved}")
        if resolved.parts[:2] in {("/", "home"), ("/", "root")}:
            raise SandboxPolicyError(f"Runtime mount under user directory rejected: {resolved}")

        if resolved not in seen:
            seen.add(resolved)
            ro_dirs.append(resolved)
            snapshot.append((resolved, lstat_info.st_dev, lstat_info.st_ino))

    # Ensure merged-usr symlinks point inside an approved runtime bind mount.
    ro_dir_set = tuple(ro_dirs)
    for symlink_path, _target in symlinks:
        resolved_target = symlink_path.resolve(strict=True)
        if not any(
            resolved_target == root or resolved_target.is_relative_to(root) for root in ro_dir_set
        ):
            raise SandboxPolicyError(
                f"Runtime symlink {symlink_path} targets path outside runtime mounts: "
                f"{resolved_target}"
            )

    return ro_dirs, symlinks, snapshot


def _validate_granted_paths(
    policy: SandboxPolicy,
    resolved_allowed_roots: tuple[Path, ...] | None,
    runtime_ro_set: AbstractSet[Path],
) -> tuple[list[Path], list[tuple[Path, int, int]]]:
    granted_mounts: list[Path] = []
    snapshot: list[tuple[Path, int, int]] = []
    seen: set[Path] = set()

    for raw in policy.granted_ro_paths:
        _validate_raw_path(raw, label="granted")
        _check_not_forbidden_root(raw, label="granted")
        if _is_sensitive_path(raw):
            raise SandboxPolicyError(f"Sensitive granted path rejected: {raw}")

        try:
            resolved = raw.resolve(strict=True)
        except OSError as exc:
            raise SandboxPolicyError(f"Granted path cannot be resolved: {raw}") from exc

        _check_not_forbidden_root(resolved, label="granted")
        if _is_sensitive_path(resolved):
            raise SandboxPolicyError(f"Sensitive resolved granted path rejected: {resolved}")

        if resolved_allowed_roots is not None and not any(
            resolved == root or resolved.is_relative_to(root) for root in resolved_allowed_roots
        ):
            raise SandboxPolicyError(f"Granted path escapes allowed_roots: {raw} -> {resolved}")

        if policy.is_excluded is not None and policy.is_excluded(resolved):
            raise SandboxPolicyError(f"Granted path is excluded by policy: {resolved}")

        if resolved in _PROTECTED_SANDBOX_TARGETS:
            raise SandboxPolicyError(f"Granted path cannot shadow sandbox root entry: {resolved}")

        try:
            st = os.stat(resolved, follow_symlinks=False)
        except OSError as exc:
            raise SandboxPolicyError(f"Cannot stat granted path: {resolved}") from exc

        if not (stat.S_ISREG(st.st_mode) or stat.S_ISDIR(st.st_mode)):
            raise SandboxPolicyError(f"Granted path must be a regular file or directory: {raw}")
        if not policy.allow_hardlinks and stat.S_ISREG(st.st_mode) and st.st_nlink > 1:
            raise SandboxPolicyError(f"Hardlinked granted file rejected: {raw}")

        if resolved in runtime_ro_set or resolved in seen:
            continue
        seen.add(resolved)
        granted_mounts.append(resolved)
        snapshot.append((resolved, st.st_dev, st.st_ino))

    return granted_mounts, snapshot


def _find_hidden_entries(
    policy: SandboxPolicy, granted_mounts: Sequence[Path]
) -> list[tuple[Path, bool]]:
    """Return ``(path, is_dir)`` for entries below granted directories that must stay hidden.

    A directory mount would otherwise expose everything in it. Hidden are credential-like
    names, paths excluded by policy, Git metadata (history can hold excluded files), hard
    links and special files such as sockets. Symlinks need no mask: inside the sandbox they
    only resolve to paths that are mounted, and those are scanned themselves.

    The scan runs once, before the spawn. A file that another process creates in a granted
    directory afterwards is visible for the rest of that (time-limited) run.
    """
    hidden: list[tuple[Path, bool]] = []
    scanned = 0
    pending = [mount for mount in granted_mounts if mount.is_dir()]
    while pending:
        directory = pending.pop()
        try:
            with os.scandir(directory) as iterator:
                entries = [
                    (Path(entry.path), entry.stat(follow_symlinks=False)) for entry in iterator
                ]
        except OSError as exc:
            raise SandboxPolicyError(f"Cannot inspect granted directory: {directory}") from exc
        for path, info in entries:
            scanned += 1
            if scanned > _MAX_SCANNED_ENTRIES:
                raise SandboxPolicyError(
                    f"Granted directories hold more than {_MAX_SCANNED_ENTRIES} entries; "
                    "grant a narrower path"
                )
            if stat.S_ISLNK(info.st_mode):
                continue
            is_dir = stat.S_ISDIR(info.st_mode)
            is_file = stat.S_ISREG(info.st_mode)
            if (
                not (is_dir or is_file)
                or path.name == ".git"
                or _is_sensitive_path(path)
                or (is_file and info.st_nlink > 1 and not policy.allow_hardlinks)
                or (policy.is_excluded is not None and policy.is_excluded(path))
            ):
                hidden.append((path, is_dir))
                if len(hidden) > _MAX_HIDDEN_PATHS:
                    raise SandboxPolicyError(
                        f"Granted directories hold more than {_MAX_HIDDEN_PATHS} excluded "
                        "entries; grant a narrower path"
                    )
            elif is_dir:
                pending.append(path)
    return hidden


def _resolve_working_dir(
    working_dir: Path | None,
    granted_mounts: Sequence[Path],
    resolved_allowed_roots: tuple[Path, ...] | None,
) -> Path:
    if working_dir is None:
        return Path("/tmp")  # noqa: S108 - private per-sandbox tmpfs mount
    _validate_raw_path(working_dir, label="working_dir")
    if working_dir == Path("/tmp"):  # noqa: S108 - private per-sandbox tmpfs mount
        return working_dir
    if _is_sensitive_path(working_dir):
        raise SandboxPolicyError(f"Sensitive working_dir rejected: {working_dir}")
    try:
        resolved = working_dir.resolve(strict=True)
    except OSError as exc:
        raise SandboxPolicyError(f"working_dir cannot be resolved: {working_dir}") from exc
    _check_not_forbidden_root(resolved, label="working_dir")
    if _is_sensitive_path(resolved):
        raise SandboxPolicyError(f"Sensitive resolved working_dir rejected: {resolved}")
    if not resolved.is_dir():
        raise SandboxPolicyError(f"working_dir is not a directory: {resolved}")
    if resolved_allowed_roots is not None and not any(
        resolved == root or resolved.is_relative_to(root) for root in resolved_allowed_roots
    ):
        raise SandboxPolicyError(f"working_dir escapes allowed_roots: {resolved}")
    if not any(resolved == mount or resolved.is_relative_to(mount) for mount in granted_mounts):
        raise SandboxPolicyError(f"working_dir must be /tmp or inside granted_ro_paths: {resolved}")
    return resolved


def build_bwrap_argv(
    policy: SandboxPolicy,
    command: Sequence[str],
    bwrap_bin: str,
    *,
    supports_tmpfs_size: bool = False,
    supports_disable_userns: bool = False,
) -> tuple[list[str], list[tuple[Path, int, int]]]:
    """Validate *policy* and construct a deny-by-default ``bwrap`` argv and mount snapshot.

    Returns ``(argv, snapshot)`` where ``snapshot`` holds ``(path, st_dev, st_ino)`` tuples
    for every host path bound or symlinked into the sandbox, for TOCTOU verification right
    before spawning ``bwrap``.
    """
    if not bwrap_bin or "\x00" in bwrap_bin:
        raise SandboxPolicyError("bwrap_bin must be a non-empty path without NUL bytes")
    validated_command = _validate_command(command)
    validated_env = _validate_limits_and_env(policy)
    resolved_allowed_roots = _resolve_allowed_roots(policy.allowed_roots)
    ro_dirs, runtime_symlinks, runtime_snapshot = _validate_runtime_mounts(policy.runtime_ro_mounts)
    granted_mounts, granted_snapshot = _validate_granted_paths(
        policy,
        resolved_allowed_roots,
        set(ro_dirs),
    )
    chdir_target = _resolve_working_dir(
        policy.working_dir,
        granted_mounts,
        resolved_allowed_roots,
    )

    argv: list[str] = [
        bwrap_bin,
        "--unshare-all",
    ]
    if supports_disable_userns:
        argv.extend(["--unshare-user", "--disable-userns"])
    argv.extend(
        [
            "--die-with-parent",
            "--new-session",
            "--cap-drop",
            "ALL",
            "--clearenv",
            "--dev",
            "/dev",
            "--proc",
            "/proc",
        ]
    )
    if supports_tmpfs_size:
        argv.extend(["--size", str(policy.writable_tmpfs_bytes)])
    argv.extend(["--tmpfs", "/tmp"])  # noqa: S108 - private per-sandbox tmpfs mount

    for mount_path in ro_dirs:
        mount_str = str(mount_path)
        argv.extend(["--ro-bind", mount_str, mount_str])
    for symlink_path, target in runtime_symlinks:
        argv.extend(["--symlink", target, str(symlink_path)])
    for granted_path in granted_mounts:
        granted_str = str(granted_path)
        argv.extend(["--ro-bind", granted_str, granted_str])

    # Masks come after every bind, so an overlapping grant cannot uncover a hidden entry.
    for hidden_path, is_dir in _find_hidden_entries(policy, granted_mounts):
        hidden_str = str(hidden_path)
        if is_dir:
            argv.extend(["--tmpfs", hidden_str, "--remount-ro", hidden_str])
        else:
            argv.extend(["--ro-bind", "/dev/null", hidden_str])

    # bwrap's root and /dev are writable tmpfs mounts with no size limit. Seal both
    # (non-recursive, after all mounts exist) so bounded /tmp is the only scratch.
    argv.extend(["--remount-ro", "/dev", "--remount-ro", "/"])
    argv.extend(["--chdir", str(chdir_target)])
    for key, value in validated_env:
        argv.extend(["--setenv", key, value])
    argv.extend(["--", *validated_command])

    return argv, [*runtime_snapshot, *granted_snapshot]


def _extract_ro_bind_sources(argv: Sequence[str]) -> set[Path]:
    sources: set[Path] = set()
    idx = 1
    while idx < len(argv):
        arg = argv[idx]
        if arg == "--":
            break
        if arg == "--ro-bind" and idx + 2 < len(argv):
            sources.add(Path(argv[idx + 1]))
            idx += 3
            continue
        idx += 1
    return sources


def verify_mount_snapshot(
    snapshot: Sequence[tuple[Path, int, int]],
    *,
    ro_bind_sources: AbstractSet[Path] | None = None,
) -> None:
    """Verify ``(path, st_dev, st_ino)`` entries against ``lstat`` right before spawn."""
    for path, expected_dev, expected_ino in snapshot:
        try:
            st = os.stat(path, follow_symlinks=False)
        except OSError as exc:
            raise SandboxPolicyError(f"TOCTOU check failed; path inaccessible: {path}") from exc
        if ro_bind_sources is not None and path in ro_bind_sources and stat.S_ISLNK(st.st_mode):
            raise SandboxPolicyError(f"TOCTOU check failed; mount replaced with symlink: {path}")
        if st.st_dev != expected_dev or st.st_ino != expected_ino:
            raise SandboxPolicyError(f"TOCTOU check failed; path identity changed: {path}")


def _read_apparmor_userns_sysctl() -> int | None:
    try:
        raw = _APPARMOR_USERNS_SYSCTL.read_text(encoding="ascii").strip()
    except OSError:
        return None
    try:
        return int(raw)
    except ValueError:
        return None


def _resolve_bwrap_binary(bwrap_bin: str | None) -> str | None:
    if bwrap_bin is None:
        return shutil.which("bwrap")
    if os.path.isabs(bwrap_bin):
        if os.path.isfile(bwrap_bin) and os.access(bwrap_bin, os.X_OK):
            return bwrap_bin
        return None
    return shutil.which(bwrap_bin)


def _find_probe_true_binary() -> str | None:
    for candidate in ("/usr/bin/true", "/bin/true"):
        if os.path.isfile(candidate) or os.path.islink(candidate):
            return candidate
    return None


def probe_bwrap_isolation(bwrap_bin: str | None = None) -> BwrapProbeResult:
    """Probe ``bwrap`` binary, AppArmor userns setting, and real namespace isolation."""
    apparmor = _read_apparmor_userns_sysctl()
    resolved = _resolve_bwrap_binary(bwrap_bin)
    if resolved is None:
        target = bwrap_bin if bwrap_bin is not None else "bwrap"
        return BwrapProbeResult(
            available=False,
            reason=f"bubblewrap executable not found ({target}); install package 'bubblewrap'",
            apparmor_restrict_unprivileged_userns=apparmor,
        )

    bwrap_version: str | None = None
    try:
        ver_proc = subprocess.run(  # noqa: S603 - validated absolute bwrap executable
            [resolved, "--version"],
            capture_output=True,
            text=True,
            env=_MINIMAL_PROBE_ENV,
            close_fds=True,
            timeout=_PROBE_TIMEOUT_S,
            check=False,
        )
        if ver_proc.returncode == 0:
            bwrap_version = ver_proc.stdout.strip() or None
    except (OSError, subprocess.TimeoutExpired) as exc:
        return BwrapProbeResult(
            available=False,
            reason=f"failed to execute {resolved} --version: {exc}",
            bwrap_path=resolved,
            apparmor_restrict_unprivileged_userns=apparmor,
        )

    supports_tmpfs_size = False
    supports_disable_userns = False
    try:
        help_proc = subprocess.run(  # noqa: S603 - validated absolute bwrap executable
            [resolved, "--help"],
            capture_output=True,
            text=True,
            env=_MINIMAL_PROBE_ENV,
            close_fds=True,
            timeout=_PROBE_TIMEOUT_S,
            check=False,
        )
        help_text = f"{help_proc.stdout}\n{help_proc.stderr}"
        supports_tmpfs_size = "--size BYTES" in help_text or "--size " in help_text
        supports_disable_userns = "--disable-userns" in help_text
    except (OSError, subprocess.TimeoutExpired):
        pass

    true_bin = _find_probe_true_binary()
    if true_bin is None:
        return BwrapProbeResult(
            available=False,
            reason="cannot locate /usr/bin/true or /bin/true for bwrap isolation probe",
            bwrap_path=resolved,
            bwrap_version=bwrap_version,
            apparmor_restrict_unprivileged_userns=apparmor,
            supports_tmpfs_size=supports_tmpfs_size,
            supports_disable_userns=supports_disable_userns,
        )

    probe_policy = SandboxPolicy(
        runtime_ro_mounts=default_runtime_ro_mounts(),
        granted_ro_paths=(),
        env_allowlist={"PATH": "/usr/bin:/bin"},
    )
    try:
        probe_argv, _snapshot = build_bwrap_argv(
            probe_policy,
            [true_bin],
            resolved,
            supports_tmpfs_size=supports_tmpfs_size,
            supports_disable_userns=supports_disable_userns,
        )
    except SandboxPolicyError as exc:
        return BwrapProbeResult(
            available=False,
            reason=f"failed to build bwrap self-check policy: {exc}",
            bwrap_path=resolved,
            bwrap_version=bwrap_version,
            apparmor_restrict_unprivileged_userns=apparmor,
            supports_tmpfs_size=supports_tmpfs_size,
            supports_disable_userns=supports_disable_userns,
        )

    try:
        probe_proc = subprocess.run(  # noqa: S603 - validated bwrap isolation probe argv
            probe_argv,
            capture_output=True,
            text=True,
            env={},
            close_fds=True,
            start_new_session=True,
            timeout=_PROBE_TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        detail = f"bwrap isolation probe failed to run: {exc}"
        if apparmor == 1:
            detail += " (kernel.apparmor_restrict_unprivileged_userns=1)"
        return BwrapProbeResult(
            available=False,
            reason=detail,
            bwrap_path=resolved,
            bwrap_version=bwrap_version,
            apparmor_restrict_unprivileged_userns=apparmor,
            supports_tmpfs_size=supports_tmpfs_size,
            supports_disable_userns=supports_disable_userns,
        )

    if probe_proc.returncode != 0:
        err_text = (probe_proc.stderr or probe_proc.stdout).strip()[:400]
        detail = f"bwrap isolation probe exited with {probe_proc.returncode}"
        if err_text:
            detail += f": {err_text}"
        if apparmor == 1:
            detail += " (Ubuntu AppArmor kernel.apparmor_restrict_unprivileged_userns=1)"
        return BwrapProbeResult(
            available=False,
            reason=detail,
            bwrap_path=resolved,
            bwrap_version=bwrap_version,
            apparmor_restrict_unprivileged_userns=apparmor,
            supports_tmpfs_size=supports_tmpfs_size,
            supports_disable_userns=supports_disable_userns,
        )

    return BwrapProbeResult(
        available=True,
        reason="ok",
        bwrap_path=resolved,
        bwrap_version=bwrap_version,
        apparmor_restrict_unprivileged_userns=apparmor,
        supports_tmpfs_size=supports_tmpfs_size,
        supports_disable_userns=supports_disable_userns,
    )


def _clamp_rlimit(limit_kind: int, desired: int) -> None:
    _cur_soft, cur_hard = resource.getrlimit(limit_kind)
    target = desired if cur_hard == resource.RLIM_INFINITY else min(desired, cur_hard)
    resource.setrlimit(limit_kind, (target, target))


def _make_preexec_limits(policy: SandboxPolicy) -> Callable[[], None]:
    mem_limit = policy.memory_limit_bytes
    cpu_limit = policy.cpu_limit_s
    nofile_limit = policy.nofile_limit

    def _apply_limits() -> None:
        if mem_limit is not None:
            _clamp_rlimit(resource.RLIMIT_AS, mem_limit)
        if cpu_limit is not None:
            _clamp_rlimit(resource.RLIMIT_CPU, cpu_limit)
        if nofile_limit is not None:
            _clamp_rlimit(resource.RLIMIT_NOFILE, nofile_limit)

    return _apply_limits


def _kill_process_group(pid: int) -> None:
    try:
        os.killpg(pid, signal.SIGKILL)
    except ProcessLookupError:
        return
    except OSError:
        return


def _communicate_bounded(
    proc: subprocess.Popen[bytes],
    *,
    stdin_data: bytes | None,
    timeout_s: float,
    max_output_bytes: int,
) -> tuple[bytes, bytes, int]:
    deadline = time.monotonic() + timeout_s
    stdout_buf = bytearray()
    stderr_buf = bytearray()
    stdin_view = memoryview(stdin_data) if stdin_data else memoryview(b"")
    stdin_offset = 0

    selector = selectors.DefaultSelector()
    try:
        if proc.stdin is not None:
            if len(stdin_view) == 0:
                proc.stdin.close()
            else:
                os.set_blocking(proc.stdin.fileno(), False)
                selector.register(proc.stdin, selectors.EVENT_WRITE, data="stdin")
        if proc.stdout is not None:
            os.set_blocking(proc.stdout.fileno(), False)
            selector.register(proc.stdout, selectors.EVENT_READ, data="stdout")
        if proc.stderr is not None:
            os.set_blocking(proc.stderr.fileno(), False)
            selector.register(proc.stderr, selectors.EVENT_READ, data="stderr")

        while selector.get_map():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                _kill_process_group(proc.pid)
                raise SandboxTimeoutError(f"Sandboxed command exceeded timeout of {timeout_s}s")
            events = selector.select(timeout=remaining)
            if not events:
                _kill_process_group(proc.pid)
                raise SandboxTimeoutError(f"Sandboxed command exceeded timeout of {timeout_s}s")
            for key, _mask in events:
                stream_name = key.data
                fileobj = key.fileobj
                fd = key.fd
                if stream_name == "stdin":
                    try:
                        written = os.write(fd, stdin_view[stdin_offset:])
                    except BrokenPipeError:
                        selector.unregister(fileobj)
                        if hasattr(fileobj, "close"):
                            fileobj.close()
                        continue
                    except BlockingIOError:
                        continue
                    stdin_offset += written
                    if stdin_offset >= len(stdin_view):
                        selector.unregister(fileobj)
                        if hasattr(fileobj, "close"):
                            fileobj.close()
                    continue

                try:
                    chunk = os.read(fd, _STDIO_READ_CHUNK)
                except BlockingIOError:
                    continue
                if not chunk:
                    selector.unregister(fileobj)
                    if hasattr(fileobj, "close"):
                        fileobj.close()
                    continue
                target = stdout_buf if stream_name == "stdout" else stderr_buf
                target.extend(chunk)
                if len(stdout_buf) + len(stderr_buf) > max_output_bytes:
                    _kill_process_group(proc.pid)
                    raise SandboxOutputLimitError(
                        f"Sandboxed output exceeded limit of {max_output_bytes} bytes"
                    )

        remaining = deadline - time.monotonic()
        if remaining <= 0:
            _kill_process_group(proc.pid)
            raise SandboxTimeoutError(f"Sandboxed command exceeded timeout of {timeout_s}s")
        try:
            returncode = proc.wait(timeout=remaining)
        except subprocess.TimeoutExpired as exc:
            _kill_process_group(proc.pid)
            raise SandboxTimeoutError(
                f"Sandboxed command exceeded timeout of {timeout_s}s"
            ) from exc
        return bytes(stdout_buf), bytes(stderr_buf), returncode
    finally:
        for key in list(selector.get_map().values()):
            selector.unregister(key.fileobj)
            if hasattr(key.fileobj, "close"):
                key.fileobj.close()
        selector.close()
        if proc.poll() is None:
            _kill_process_group(proc.pid)
            with contextlib.suppress(subprocess.TimeoutExpired):
                proc.wait(timeout=2.0)


def run_sandboxed(
    policy: SandboxPolicy,
    command: Sequence[str],
    *,
    bwrap_bin: str | None = None,
    stdin_data: bytes | None = None,
) -> SandboxResult:
    """Run *command* strictly inside a validated ``bwrap`` sandbox, failing closed."""
    probe = probe_bwrap_isolation(bwrap_bin)
    if not probe.available or probe.bwrap_path is None:
        raise SandboxUnavailableError(probe.reason)

    argv, snapshot = build_bwrap_argv(
        policy,
        command,
        probe.bwrap_path,
        supports_tmpfs_size=probe.supports_tmpfs_size,
        supports_disable_userns=probe.supports_disable_userns,
    )
    verify_mount_snapshot(snapshot, ro_bind_sources=_extract_ro_bind_sources(argv))

    proc = subprocess.Popen(  # noqa: S603 - validated bwrap argv and absolute executable
        argv,
        stdin=subprocess.PIPE if stdin_data is not None else subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env={},
        close_fds=True,
        start_new_session=True,
        preexec_fn=_make_preexec_limits(policy),
    )
    stdout, stderr, returncode = _communicate_bounded(
        proc,
        stdin_data=stdin_data,
        timeout_s=policy.timeout_s,
        max_output_bytes=policy.max_output_bytes,
    )
    return SandboxResult(
        returncode=returncode,
        stdout=stdout,
        stderr=stderr,
        bwrap_version=probe.bwrap_version,
    )


def _reject_non_finite_json(value: str) -> Any:
    raise SandboxPolicyError(f"Non-standard JSON constant rejected: {value}")


def evaluate_launch_json(
    policy: SandboxPolicy,
    evaluator_command: Sequence[str],
    *,
    bwrap_bin: str | None = None,
    stdin_data: bytes | None = None,
) -> dict[str, Any]:
    """Execute a launch evaluator inside ``bwrap`` and parse strict bounded JSON object output."""
    result = run_sandboxed(
        policy,
        evaluator_command,
        bwrap_bin=bwrap_bin,
        stdin_data=stdin_data,
    )
    if result.returncode != 0:
        err_preview = result.stderr.decode("utf-8", errors="replace").strip()[:400]
        detail = f"Sandboxed evaluator exited with code {result.returncode}"
        if err_preview:
            detail += f": {err_preview}"
        raise SandboxPolicyError(detail)
    if len(result.stdout) > policy.max_output_bytes:
        raise SandboxOutputLimitError(
            f"Evaluator stdout exceeded limit of {policy.max_output_bytes} bytes"
        )
    if not result.stdout.strip():
        raise SandboxPolicyError("Evaluator produced empty stdout; expected JSON object")
    try:
        text = result.stdout.decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        raise SandboxPolicyError("Evaluator stdout is not valid UTF-8") from exc
    try:
        parsed: Any = json.loads(text, parse_constant=_reject_non_finite_json)
    except json.JSONDecodeError as exc:
        raise SandboxPolicyError(f"Evaluator stdout is not valid JSON: {exc}") from exc
    if not isinstance(parsed, dict):
        raise SandboxPolicyError(
            f"Evaluator stdout must be a JSON object, got {type(parsed).__name__}"
        )
    return parsed
