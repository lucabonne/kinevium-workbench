"""Compatibility layer for Ubuntu's python3-websockets and python3-cryptography.

Ubuntu 22.04 and 24.04 ship different versions of both libraries, and the websockets API
changed between major versions. The rest of the agent must import these libraries ONLY
through this package (design §15.2, D30, D60).

Startup version verification fails closed when either library reports a major version not
explicitly tested in CI.
"""

from __future__ import annotations

import platform
import re
from dataclasses import dataclass
from pathlib import Path

from kinevium_agent.compat.crypto import (
    build_client_ssl_context,
    build_pairing_client_ssl_context,
    build_server_ssl_context,
    cert_fingerprint_sha256,
    cert_pem_to_der,
    cert_validity_window,
    create_self_signed_cert,
    format_fingerprint_colon,
    generate_ec_keypair,
    installed_cryptography_version,
    load_cert_pem,
    load_private_key_pem,
    public_key_matches_cert,
    serialize_cert_pem,
    serialize_private_key_pem,
)
from kinevium_agent.compat.ws import (
    WsConnection,
    WsHandler,
    WsHandshakeError,
    WsServerHandle,
    connect_tls,
    installed_websockets_version,
    serve_tls,
)

# Major versions validated for Ubuntu 22.04 (9 / 3) and Ubuntu 24.04 (10 / 41).
TESTED_WEBSOCKETS_MAJORS: frozenset[int] = frozenset({9, 10})
TESTED_CRYPTOGRAPHY_MAJORS: frozenset[int] = frozenset({3, 41})

_VERSION_RE = re.compile(r"^([0-9]+)(?:\.[0-9A-Za-z_+-]+)*$")


class CompatVersionError(RuntimeError):
    """Raised when an agent apt dependency is missing, malformed, or untested."""


@dataclass(frozen=True)
class CompatReport:
    """Runtime environment and apt dependency versions captured at startup."""

    python_version: str
    platform: str
    machine: str
    os_release: str
    websockets_version: str
    websockets_major: int
    cryptography_version: str
    cryptography_major: int

    def to_dict(self) -> dict[str, str | int]:
        """Serialize the report as a JSON-compatible dictionary."""
        return {
            "python_version": self.python_version,
            "platform": self.platform,
            "machine": self.machine,
            "os_release": self.os_release,
            "websockets_version": self.websockets_version,
            "websockets_major": self.websockets_major,
            "cryptography_version": self.cryptography_version,
            "cryptography_major": self.cryptography_major,
        }


def _parse_major(package_name: str, version: str, tested_majors: frozenset[int]) -> int:
    match = _VERSION_RE.match(version.strip()) if isinstance(version, str) else None
    if match is None:
        raise CompatVersionError(
            f"Malformed {package_name} version {version!r}; "
            f"tested major versions: {sorted(tested_majors)}. Refusing to start (design D60)."
        )
    return int(match.group(1))


def _read_os_release() -> str:
    os_release_path = Path("/etc/os-release")
    try:
        lines = os_release_path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return "unknown"
    for line in lines:
        if line.startswith("PRETTY_NAME="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    return "unknown"


def verify_runtime_versions(
    websockets_version: str | None = None,
    cryptography_version: str | None = None,
) -> CompatReport:
    """Validate installed (or supplied) library major versions; fail closed if untested."""
    errors: list[str] = []

    if websockets_version is None:
        try:
            ws_ver = installed_websockets_version()
        except RuntimeError as exc:
            raise CompatVersionError(str(exc)) from exc
    else:
        ws_ver = websockets_version

    if cryptography_version is None:
        try:
            crypto_ver = installed_cryptography_version()
        except RuntimeError as exc:
            raise CompatVersionError(str(exc)) from exc
    else:
        crypto_ver = cryptography_version

    ws_major = -1
    try:
        ws_major = _parse_major("websockets", ws_ver, TESTED_WEBSOCKETS_MAJORS)
    except CompatVersionError as exc:
        errors.append(str(exc))
    else:
        if ws_major not in TESTED_WEBSOCKETS_MAJORS:
            errors.append(
                f"Unsupported websockets version {ws_ver!r} (major {ws_major}); "
                f"tested major versions: {sorted(TESTED_WEBSOCKETS_MAJORS)}. "
                "Refusing to start (design D60)."
            )

    crypto_major = -1
    try:
        crypto_major = _parse_major("cryptography", crypto_ver, TESTED_CRYPTOGRAPHY_MAJORS)
    except CompatVersionError as exc:
        errors.append(str(exc))
    else:
        if crypto_major not in TESTED_CRYPTOGRAPHY_MAJORS:
            errors.append(
                f"Unsupported cryptography version {crypto_ver!r} (major {crypto_major}); "
                f"tested major versions: {sorted(TESTED_CRYPTOGRAPHY_MAJORS)}. "
                "Refusing to start (design D60)."
            )

    if errors:
        raise CompatVersionError("; ".join(errors))

    return CompatReport(
        python_version=platform.python_version(),
        platform=platform.platform(),
        machine=platform.machine(),
        os_release=_read_os_release(),
        websockets_version=ws_ver,
        websockets_major=ws_major,
        cryptography_version=crypto_ver,
        cryptography_major=crypto_major,
    )


def describe_runtime(
    websockets_version: str | None = None,
    cryptography_version: str | None = None,
) -> dict[str, object]:
    """Return a secret-free, machine-readable record of the installed apt API surface.

    Never raises for an untested version: ``supported`` is False and ``errors`` explains why,
    so CI logs can record what each OS/architecture combination actually installs.
    """
    detected: dict[str, object] = {
        "python_version": platform.python_version(),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "os_release": _read_os_release(),
        "tested_websockets_majors": sorted(TESTED_WEBSOCKETS_MAJORS),
        "tested_cryptography_majors": sorted(TESTED_CRYPTOGRAPHY_MAJORS),
    }
    errors: list[str] = []
    try:
        ws_ver = websockets_version or installed_websockets_version()
        detected["websockets_version"] = ws_ver
        detected["websockets_major"] = _parse_major("websockets", ws_ver, frozenset())
    except (RuntimeError, CompatVersionError) as exc:
        errors.append(str(exc))
    try:
        cr_ver = cryptography_version or installed_cryptography_version()
        detected["cryptography_version"] = cr_ver
        detected["cryptography_major"] = _parse_major("cryptography", cr_ver, frozenset())
    except (RuntimeError, CompatVersionError) as exc:
        errors.append(str(exc))
    try:
        verify_runtime_versions(websockets_version, cryptography_version)
    except CompatVersionError as exc:
        errors.append(str(exc))
    detected["supported"] = not errors
    detected["errors"] = errors
    return detected


__all__ = [
    "describe_runtime",
    "TESTED_CRYPTOGRAPHY_MAJORS",
    "TESTED_WEBSOCKETS_MAJORS",
    "CompatReport",
    "CompatVersionError",
    "WsConnection",
    "WsHandler",
    "WsHandshakeError",
    "WsServerHandle",
    "build_client_ssl_context",
    "build_pairing_client_ssl_context",
    "build_server_ssl_context",
    "cert_fingerprint_sha256",
    "cert_pem_to_der",
    "cert_validity_window",
    "connect_tls",
    "create_self_signed_cert",
    "format_fingerprint_colon",
    "generate_ec_keypair",
    "load_cert_pem",
    "load_private_key_pem",
    "public_key_matches_cert",
    "serialize_cert_pem",
    "serialize_private_key_pem",
    "serve_tls",
    "verify_runtime_versions",
]
