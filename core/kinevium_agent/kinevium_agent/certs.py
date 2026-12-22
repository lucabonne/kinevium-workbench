"""Certificate lifecycle, pinning, revocation, and owner-only state storage.

Implements 1-year self-signed EC P-256 identities with 30-day renewal reminders,
mutual renewal over an existing mTLS channel, revocation callbacks (terminating
active sessions and invalidating pending approvals), and explicit re-pairing reset
(design §9.4, D29, D40, D57).

Uses only Python stdlib and ``kinevium_agent.compat`` (design D30, D60).
"""

from __future__ import annotations

import contextlib
import hmac
import json
import os
import secrets
import ssl
import stat
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from kinevium_agent.compat import (
    WsConnection,
    cert_fingerprint_sha256,
    cert_validity_window,
    create_self_signed_cert,
    generate_ec_keypair,
    load_private_key_pem,
    public_key_matches_cert,
    serialize_cert_pem,
    serialize_private_key_pem,
)

CERT_VALIDITY_DAYS = 365
RENEWAL_WINDOW_DAYS = 30
DIR_MODE = 0o700
FILE_MODE = 0o600
TRUST_STATE_VERSION = 1

_IDENTITY_KEY_FILE = "identity.key"
_IDENTITY_CERT_FILE = "identity.crt"
_TRUST_STATE_FILE = "trust_state.json"
_MAX_STATE_FILE_BYTES = 1024 * 1024


class CertStoreError(RuntimeError):
    """Base error for certificate storage and trust verification failures."""


class InsecureStateDirError(CertStoreError):
    """Raised when the state directory or a persisted file violates security checks."""


class CertificateExpiredError(CertStoreError):
    """Raised when a certificate is expired or not yet valid."""


class CertificateRevokedError(CertStoreError):
    """Raised when a certificate fingerprint is on the revocation list."""


class PinMismatchError(CertStoreError):
    """Raised when a peer certificate does not match an expected or stored pin."""


class KeyMismatchError(CertStoreError):
    """Raised when a private key does not match the corresponding certificate."""


def _utc_now(now: datetime | None = None) -> datetime:
    if now is None:
        return datetime.now(timezone.utc)
    if now.tzinfo is None:
        return now.replace(tzinfo=timezone.utc)
    return now.astimezone(timezone.utc)


def normalize_fingerprint(fp_hex: str) -> str:
    """Validate and normalize a 64-character lowercase SHA-256 hex fingerprint."""
    normalized = fp_hex.strip().lower().replace(":", "")
    if len(normalized) != 64:
        raise ValueError(
            f"Expected 64 hex characters for SHA-256 fingerprint, got {len(normalized)}"
        )
    try:
        bytes.fromhex(normalized)
    except ValueError as exc:
        raise ValueError("SHA-256 fingerprint contains non-hexadecimal characters") from exc
    return normalized


def der_to_pem(cert_der: bytes) -> bytes:
    """Convert DER-encoded X.509 certificate bytes to PEM bytes using stdlib."""
    return ssl.DER_cert_to_PEM_cert(cert_der).encode("ascii")


def _to_pem_bytes(cert_pem_or_der: bytes) -> bytes:
    if cert_pem_or_der.lstrip().startswith(b"-----BEGIN CERTIFICATE-----"):
        # Canonicalize by parsing validity/fingerprint via compat first.
        cert_fingerprint_sha256(cert_pem_or_der)
        return cert_pem_or_der.strip() + b"\n"
    cert_fingerprint_sha256(cert_pem_or_der)
    return der_to_pem(cert_pem_or_der)


def is_cert_valid(cert_pem_or_der: bytes, now: datetime | None = None) -> bool:
    """Return True when ``cert_pem_or_der`` parses cleanly and is valid at ``now``."""
    try:
        not_before, not_after = cert_validity_window(cert_pem_or_der)
    except (ValueError, TypeError):
        return False
    check_time = _utc_now(now)
    return not_before <= check_time < not_after


def exceeds_max_validity(cert_pem_or_der: bytes) -> bool:
    """Return True when a certificate lasts longer than the one year KINEVIUM allows (D57)."""
    not_before, not_after = cert_validity_window(cert_pem_or_der)
    return not_after - not_before > timedelta(days=CERT_VALIDITY_DAYS)


def is_renewal_due(not_after: datetime, now: datetime | None = None) -> bool:
    """Return True from ``RENEWAL_WINDOW_DAYS`` before ``not_after`` (D57)."""
    return not_after - _utc_now(now) <= timedelta(days=RENEWAL_WINDOW_DAYS)


def validate_private_dir(path: Path) -> None:
    """Verify ``path`` is a real owner-only (0700) directory, rejecting symlinks and bad UIDs."""
    try:
        st = os.lstat(path)
    except OSError as exc:
        raise InsecureStateDirError(f"Cannot inspect state directory {path}: {exc}") from exc

    if stat.S_ISLNK(st.st_mode):
        raise InsecureStateDirError(f"State directory must not be a symlink: {path}")
    if not stat.S_ISDIR(st.st_mode):
        raise InsecureStateDirError(f"State path is not a directory: {path}")
    if st.st_uid != os.getuid():
        raise InsecureStateDirError(
            f"State directory {path} is owned by UID {st.st_uid}, expected {os.getuid()}"
        )
    mode = stat.S_IMODE(st.st_mode)
    if mode & 0o077 != 0:
        raise InsecureStateDirError(
            f"State directory {path} has insecure permissions {oct(mode)}; must be owner-only 0700"
        )


def ensure_private_dir(path: Path) -> Path:
    """Create ``path`` with mode 0700 if missing; validate strictly if it already exists."""
    if os.path.lexists(path):
        validate_private_dir(path)
        return path
    path.mkdir(parents=True, mode=DIR_MODE, exist_ok=False)
    # Apply explicit mode in case process umask masked or altered directory bits.
    dir_fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY)
    try:
        os.fchmod(dir_fd, DIR_MODE)
    finally:
        os.close(dir_fd)
    validate_private_dir(path)
    return path


def _validate_file_stat(path: Path, st: os.stat_result) -> None:
    if stat.S_ISLNK(st.st_mode):
        raise InsecureStateDirError(f"State file must not be a symlink: {path}")
    if not stat.S_ISREG(st.st_mode):
        raise InsecureStateDirError(f"State path is not a regular file: {path}")
    if st.st_uid != os.getuid():
        raise InsecureStateDirError(
            f"State file {path} is owned by UID {st.st_uid}, expected {os.getuid()}"
        )
    mode = stat.S_IMODE(st.st_mode)
    if mode & 0o077 != 0:
        raise InsecureStateDirError(
            f"State file {path} has insecure permissions {oct(mode)}; must be owner-only 0600"
        )


def read_private_file(path: Path, *, max_bytes: int = _MAX_STATE_FILE_BYTES) -> bytes:
    """Read an owner-only regular file while rejecting symlinks, wrong UID, and TOCTOU swaps."""
    parent = path.parent
    validate_private_dir(parent)
    try:
        lst = os.lstat(path)
    except OSError as exc:
        raise InsecureStateDirError(f"Cannot inspect state file {path}: {exc}") from exc
    _validate_file_stat(path, lst)

    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError as exc:
        raise InsecureStateDirError(f"Refusing to open state file {path}: {exc}") from exc
    try:
        fst = os.fstat(fd)
        _validate_file_stat(path, fst)
        if fst.st_ino != lst.st_ino or fst.st_dev != lst.st_dev:
            raise InsecureStateDirError(f"State file changed during open: {path}")
        if fst.st_size > max_bytes:
            raise CertStoreError(f"State file exceeds maximum size ({max_bytes} bytes): {path}")
        chunks: list[bytes] = []
        remaining = max_bytes + 1
        while remaining > 0:
            chunk = os.read(fd, min(65536, remaining))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        data = b"".join(chunks)
        if len(data) > max_bytes:
            raise CertStoreError(f"State file exceeds maximum size ({max_bytes} bytes): {path}")
        return data
    finally:
        os.close(fd)


def write_private_file(directory: Path, filename: str, data: bytes) -> Path:
    """Atomically write ``data`` to an owner-only (0600) file inside ``directory``."""
    if "/" in filename or "\\" in filename or filename in ("", ".", ".."):
        raise ValueError(f"Invalid state filename: {filename!r}")
    ensure_private_dir(directory)

    target = directory / filename
    if os.path.lexists(target):
        lst = os.lstat(target)
        _validate_file_stat(target, lst)

    tmp_name = f".{filename}.{secrets.token_hex(8)}.tmp"
    tmp_path = directory / tmp_name
    fd = os.open(tmp_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, FILE_MODE)
    try:
        os.fchmod(fd, FILE_MODE)
        view = memoryview(data)
        written = 0
        while written < len(view):
            written += os.write(fd, view[written:])
        os.fsync(fd)
    except Exception:
        os.close(fd)
        with contextlib.suppress(OSError):
            tmp_path.unlink()
        raise
    os.close(fd)

    try:
        os.replace(tmp_path, target)
    except Exception:
        with contextlib.suppress(OSError):
            tmp_path.unlink()
        raise

    # Best-effort directory fsync so renames survive crashes cleanly.
    with contextlib.suppress(OSError):
        dir_fd = os.open(directory, os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
    return target


@dataclass(frozen=True)
class IdentityInfo:
    """Local agent or client identity material and validity metadata."""

    cert_pem: bytes
    key_pem: bytes
    fingerprint_hex: str
    not_before: datetime
    not_after: datetime


@dataclass(frozen=True)
class PeerRecord:
    """Pinned remote peer certificate metadata stored in ``trust_state.json``."""

    fingerprint_hex: str
    cert_pem: bytes
    not_before: datetime
    not_after: datetime
    pinned_at: datetime
    label: str = ""
    provenance: str = "interactive_pairing"


RevocationCallback = Callable[[str], None]


class CertStore:
    """Owner-only certificate, peer pin, and revocation store (1-year lifecycle, D57)."""

    def __init__(
        self,
        state_dir: Path,
        *,
        on_revoke: RevocationCallback | None = None,
        on_invalidate_approvals: RevocationCallback | None = None,
    ) -> None:
        self._state_dir = state_dir
        self._revocation_hooks: list[RevocationCallback] = []
        if on_revoke is not None:
            self._revocation_hooks.append(on_revoke)
        if on_invalidate_approvals is not None:
            self._revocation_hooks.append(on_invalidate_approvals)
        ensure_private_dir(self._state_dir)

    @property
    def state_dir(self) -> Path:
        return self._state_dir

    def register_revocation_hook(self, callback: RevocationCallback) -> None:
        """Register a callback invoked with the revoked fingerprint hex on revocation/reset."""
        self._revocation_hooks.append(callback)

    def _notify_revoked(self, fingerprint_hex: str) -> None:
        errors: list[Exception] = []
        for hook in list(self._revocation_hooks):
            try:
                hook(fingerprint_hex)
            except Exception as exc:
                errors.append(exc)
        if errors:
            raise errors[0]

    def _key_path(self) -> Path:
        return self._state_dir / _IDENTITY_KEY_FILE

    def _cert_path(self) -> Path:
        return self._state_dir / _IDENTITY_CERT_FILE

    def _trust_path(self) -> Path:
        return self._state_dir / _TRUST_STATE_FILE

    def _empty_state(self) -> dict[str, Any]:
        return {
            "version": TRUST_STATE_VERSION,
            "identity": None,
            "peers": {},
            "revoked": {},
            "retired_identities": [],
        }

    def _load_state(self) -> dict[str, Any]:
        validate_private_dir(self._state_dir)
        path = self._trust_path()
        if not os.path.lexists(path):
            return self._empty_state()
        raw = read_private_file(path)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise CertStoreError(f"Corrupt trust state file {path}: {exc}") from exc
        if not isinstance(data, dict):
            raise CertStoreError(f"Trust state must be a JSON object: {path}")
        state = self._empty_state()
        if isinstance(data.get("identity"), dict):
            state["identity"] = dict(data["identity"])
        if isinstance(data.get("peers"), dict):
            state["peers"] = dict(data["peers"])
        if isinstance(data.get("revoked"), dict):
            state["revoked"] = dict(data["revoked"])
        if isinstance(data.get("retired_identities"), list):
            state["retired_identities"] = list(data["retired_identities"])
        return state

    def _save_state(self, state: dict[str, Any]) -> None:
        encoded = (json.dumps(state, indent=2, sort_keys=True) + "\n").encode("utf-8")
        write_private_file(self._state_dir, _TRUST_STATE_FILE, encoded)

    def _build_identity_info(self, cert_pem: bytes, key_pem: bytes) -> IdentityInfo:
        try:
            key = load_private_key_pem(key_pem)
        except Exception as exc:
            raise CertStoreError(f"Invalid identity private key: {exc}") from exc
        if not public_key_matches_cert(key, cert_pem):
            raise KeyMismatchError("Identity private key does not match certificate public key")
        fp = cert_fingerprint_sha256(cert_pem)
        not_before, not_after = cert_validity_window(cert_pem)
        return IdentityInfo(
            cert_pem=cert_pem,
            key_pem=key_pem,
            fingerprint_hex=fp,
            not_before=not_before,
            not_after=not_after,
        )

    def generate_identity(
        self,
        common_name: str,
        *,
        validity_days: int = CERT_VALIDITY_DAYS,
        overwrite: bool = False,
    ) -> IdentityInfo:
        """Generate and persist a self-signed EC P-256 identity (default 365 days)."""
        validate_private_dir(self._state_dir)
        if not overwrite and (
            os.path.lexists(self._key_path()) or os.path.lexists(self._cert_path())
        ):
            raise CertStoreError("Identity already exists; pass overwrite=True to replace")
        key = generate_ec_keypair()
        cert = create_self_signed_cert(key, common_name=common_name, validity_days=validity_days)
        cert_pem = serialize_cert_pem(cert)
        key_pem = serialize_private_key_pem(key)
        info = self._build_identity_info(cert_pem, key_pem)

        state = self._load_state()
        prev_identity = state.get("identity")
        if isinstance(prev_identity, dict) and isinstance(
            prev_identity.get("fingerprint_hex"), str
        ):
            old_fp = prev_identity["fingerprint_hex"]
            if old_fp != info.fingerprint_hex:
                state["retired_identities"].append(old_fp)
                state["revoked"][old_fp] = {
                    "revoked_at": _utc_now().isoformat(),
                    "reason": "identity_replaced",
                }
        state["identity"] = {
            "fingerprint_hex": info.fingerprint_hex,
            "not_before": info.not_before.isoformat(),
            "not_after": info.not_after.isoformat(),
        }
        write_private_file(self._state_dir, _IDENTITY_KEY_FILE, info.key_pem)
        write_private_file(self._state_dir, _IDENTITY_CERT_FILE, info.cert_pem)
        self._save_state(state)
        return info

    def load_identity(self) -> IdentityInfo:
        """Load the persisted identity and verify that the private key matches the certificate."""
        validate_private_dir(self._state_dir)
        key_pem = read_private_file(self._key_path())
        cert_pem = read_private_file(self._cert_path())
        return self._build_identity_info(cert_pem, key_pem)

    def load_or_create_identity(
        self,
        common_name: str,
        *,
        validity_days: int = CERT_VALIDITY_DAYS,
    ) -> IdentityInfo:
        """Load an existing valid-format identity, or create a new 1-year identity if absent."""
        validate_private_dir(self._state_dir)
        has_key = os.path.lexists(self._key_path())
        has_cert = os.path.lexists(self._cert_path())
        if has_key != has_cert:
            raise CertStoreError(
                "Incomplete identity material in state dir (missing key or certificate)"
            )
        if not has_key:
            return self.generate_identity(common_name, validity_days=validity_days)
        info = self.load_identity()
        state = self._load_state()
        if state.get("identity") is None:
            state["identity"] = {
                "fingerprint_hex": info.fingerprint_hex,
                "not_before": info.not_before.isoformat(),
                "not_after": info.not_after.isoformat(),
            }
            self._save_state(state)
        return info

    def needs_renewal(
        self,
        now: datetime | None = None,
    ) -> bool:
        """Return True when the local identity has 30 days or less left."""
        return is_renewal_due(self.load_identity().not_after, now)

    def prepare_renewal_candidate(
        self,
        common_name: str,
        *,
        validity_days: int = CERT_VALIDITY_DAYS,
    ) -> IdentityInfo:
        """Generate a replacement identity in memory without touching persisted files."""
        key = generate_ec_keypair()
        cert = create_self_signed_cert(key, common_name=common_name, validity_days=validity_days)
        cert_pem = serialize_cert_pem(cert)
        key_pem = serialize_private_key_pem(key)
        return self._build_identity_info(cert_pem, key_pem)

    def commit_identity_renewal(
        self,
        candidate: IdentityInfo,
        *,
        now: datetime | None = None,
    ) -> IdentityInfo:
        """Verify and atomically persist a prepared renewal identity, retiring the old one."""
        verified = self._build_identity_info(candidate.cert_pem, candidate.key_pem)
        if not is_cert_valid(verified.cert_pem, now=now):
            raise CertificateExpiredError("Renewal candidate certificate is not currently valid")

        old_fp: str | None = None
        if os.path.lexists(self._cert_path()):
            old_fp = cert_fingerprint_sha256(read_private_file(self._cert_path()))
            if hmac.compare_digest(old_fp, verified.fingerprint_hex):
                raise CertStoreError("Renewal candidate must differ from current identity")

        state = self._load_state()
        if old_fp is not None:
            state["retired_identities"].append(old_fp)
            state["revoked"][old_fp] = {
                "revoked_at": _utc_now(now).isoformat(),
                "reason": "rotated",
            }
        state["identity"] = {
            "fingerprint_hex": verified.fingerprint_hex,
            "not_before": verified.not_before.isoformat(),
            "not_after": verified.not_after.isoformat(),
        }
        write_private_file(self._state_dir, _IDENTITY_KEY_FILE, verified.key_pem)
        write_private_file(self._state_dir, _IDENTITY_CERT_FILE, verified.cert_pem)
        self._save_state(state)
        return verified

    def pin_peer(
        self,
        cert_pem_or_der: bytes,
        *,
        label: str = "",
        provenance: str = "interactive_pairing",
        now: datetime | None = None,
    ) -> PeerRecord:
        """Validate and persist a peer certificate pin."""
        cert_pem = _to_pem_bytes(cert_pem_or_der)
        if not is_cert_valid(cert_pem, now=now):
            raise CertificateExpiredError("Cannot pin an expired or not-yet-valid certificate")
        if exceeds_max_validity(cert_pem):
            raise CertStoreError("Cannot pin a certificate valid for more than one year")
        fp = cert_fingerprint_sha256(cert_pem)
        state = self._load_state()
        if fp in state["revoked"]:
            raise CertificateRevokedError(f"Certificate {fp} has been revoked")

        not_before, not_after = cert_validity_window(cert_pem)
        pinned_at = _utc_now(now)
        state["peers"][fp] = {
            "cert_pem": cert_pem.decode("ascii"),
            "not_before": not_before.isoformat(),
            "not_after": not_after.isoformat(),
            "pinned_at": pinned_at.isoformat(),
            "label": label,
            "provenance": provenance,
        }
        self._save_state(state)
        return PeerRecord(
            fingerprint_hex=fp,
            cert_pem=cert_pem,
            not_before=not_before,
            not_after=not_after,
            pinned_at=pinned_at,
            label=label,
            provenance=provenance,
        )

    def _peer_from_entry(self, fp: str, entry: dict[str, Any]) -> PeerRecord:
        return PeerRecord(
            fingerprint_hex=fp,
            cert_pem=str(entry["cert_pem"]).encode("ascii"),
            not_before=datetime.fromisoformat(str(entry["not_before"])),
            not_after=datetime.fromisoformat(str(entry["not_after"])),
            pinned_at=datetime.fromisoformat(str(entry["pinned_at"])),
            label=str(entry.get("label", "")),
            provenance=str(entry.get("provenance", "unknown")),
        )

    def get_peer(self, fingerprint_hex: str) -> PeerRecord | None:
        fp = normalize_fingerprint(fingerprint_hex)
        state = self._load_state()
        entry = state["peers"].get(fp)
        if not isinstance(entry, dict):
            return None
        return self._peer_from_entry(fp, entry)

    def list_peers(self) -> list[PeerRecord]:
        state = self._load_state()
        return [
            self._peer_from_entry(fp, entry)
            for fp, entry in sorted(state["peers"].items())
            if isinstance(entry, dict)
        ]

    def list_revoked(self) -> list[tuple[str, str, str]]:
        """Return ``(fingerprint_hex, revoked_at_iso, reason)`` for every revoked fingerprint."""
        state = self._load_state()
        result: list[tuple[str, str, str]] = []
        for fp, entry in sorted(state["revoked"].items()):
            if isinstance(entry, dict):
                result.append(
                    (str(fp), str(entry.get("revoked_at", "")), str(entry.get("reason", "")))
                )
            else:
                result.append((str(fp), "", ""))
        return result

    def trusted_peer_pems(self, now: datetime | None = None) -> list[bytes]:
        """Return PEM bytes for all pinned peers that are neither revoked nor expired."""
        state = self._load_state()
        revoked = state["revoked"]
        result: list[bytes] = []
        for fp, entry in sorted(state["peers"].items()):
            if fp in revoked or not isinstance(entry, dict):
                continue
            pem = str(entry["cert_pem"]).encode("ascii")
            if is_cert_valid(pem, now=now):
                result.append(pem)
        return result

    def is_revoked(self, fingerprint_hex: str) -> bool:
        fp = normalize_fingerprint(fingerprint_hex)
        state = self._load_state()
        return fp in state["revoked"]

    def verify_peer_cert(
        self,
        cert_pem_or_der: bytes,
        *,
        expected_fingerprint: str | None = None,
        now: datetime | None = None,
    ) -> str:
        """Verify peer cert is valid, unrevoked, pinned, and matches any expected fingerprint."""
        fp = cert_fingerprint_sha256(cert_pem_or_der)
        state = self._load_state()
        if fp in state["revoked"]:
            raise CertificateRevokedError(f"Peer certificate {fp} is revoked")
        if not is_cert_valid(cert_pem_or_der, now=now):
            raise CertificateExpiredError(f"Peer certificate {fp} is expired or not yet valid")
        if expected_fingerprint is not None:
            expected_norm = normalize_fingerprint(expected_fingerprint)
            if not hmac.compare_digest(fp, expected_norm):
                raise PinMismatchError("Peer certificate fingerprint does not match expected pin")
        if fp not in state["peers"]:
            raise PinMismatchError(f"Peer certificate {fp} is not pinned")
        return fp

    def revoke_peer(
        self,
        fingerprint_hex: str,
        *,
        reason: str = "operator_revoked",
        now: datetime | None = None,
    ) -> None:
        """Revoke a peer fingerprint, persist state, and invoke active revocation hooks.

        Certificates the peer renewed to are the same association, so they are revoked too.
        """
        state = self._load_state()
        chain = self._renewal_chain(state, normalize_fingerprint(fingerprint_hex))
        for index, fp in enumerate(chain):
            state["peers"].pop(fp, None)
            entry = {"revoked_at": _utc_now(now).isoformat(), "reason": reason}
            if index + 1 < len(chain):
                entry["rotated_to"] = chain[index + 1]
            state["revoked"][fp] = entry
        self._save_state(state)
        for fp in chain:
            self._notify_revoked(fp)

    @staticmethod
    def _renewal_chain(state: dict[str, Any], fingerprint_hex: str) -> list[str]:
        """Return ``fingerprint_hex`` followed by every certificate it was renewed to."""
        chain = [fingerprint_hex]
        while True:
            entry = state["revoked"].get(chain[-1])
            successor = entry.get("rotated_to") if isinstance(entry, dict) else None
            if not isinstance(successor, str) or successor in chain:
                return chain
            chain.append(successor)

    def current_peer_fingerprint(self, fingerprint_hex: str) -> str:
        """Return the fingerprint a peer uses now, following its certificate renewals."""
        return self._renewal_chain(self._load_state(), normalize_fingerprint(fingerprint_hex))[-1]

    def rotate_peer_pin(
        self,
        old_fingerprint_hex: str,
        new_cert_pem_or_der: bytes,
        *,
        now: datetime | None = None,
        notify_revocation: bool = False,
    ) -> PeerRecord:
        """Atomically pin a replacement peer cert and retire/revoke the previous pin."""
        old_fp = normalize_fingerprint(old_fingerprint_hex)
        new_pem = _to_pem_bytes(new_cert_pem_or_der)
        new_fp = cert_fingerprint_sha256(new_pem)
        if hmac.compare_digest(old_fp, new_fp):
            raise CertStoreError("Replacement peer certificate must differ from the old pin")
        if not is_cert_valid(new_pem, now=now):
            raise CertificateExpiredError("Replacement peer certificate is not currently valid")
        if exceeds_max_validity(new_pem):
            raise CertStoreError("Replacement peer certificate is valid for more than one year")

        state = self._load_state()
        if old_fp in state["revoked"]:
            raise CertificateRevokedError(f"Cannot rotate already revoked peer {old_fp}")
        if old_fp not in state["peers"]:
            raise PinMismatchError(f"Peer {old_fp} is not currently pinned")
        if new_fp in state["revoked"]:
            raise CertificateRevokedError(f"Replacement certificate {new_fp} is revoked")

        old_entry = state["peers"].pop(old_fp)
        label = str(old_entry.get("label", "")) if isinstance(old_entry, dict) else ""
        check_time = _utc_now(now)
        not_before, not_after = cert_validity_window(new_pem)

        state["revoked"][old_fp] = {
            "revoked_at": check_time.isoformat(),
            "reason": "rotated",
            "rotated_to": new_fp,
        }
        state["peers"][new_fp] = {
            "cert_pem": new_pem.decode("ascii"),
            "not_before": not_before.isoformat(),
            "not_after": not_after.isoformat(),
            "pinned_at": check_time.isoformat(),
            "label": label,
            "provenance": "mtls_renewal",
        }
        self._save_state(state)
        if notify_revocation:
            self._notify_revoked(old_fp)
        return PeerRecord(
            fingerprint_hex=new_fp,
            cert_pem=new_pem,
            not_before=not_before,
            not_after=not_after,
            pinned_at=check_time,
            label=label,
            provenance="mtls_renewal",
        )

    def repair_reset(self, *, revoke_reason: str = "repair_reset") -> list[str]:
        """Revoke all prior peer associations and drop local identity for explicit re-pairing.

        Revoked fingerprints remain persisted so old peer certificates stay rejected even
        after a fresh identity is generated and interactively paired.
        """
        state = self._load_state()
        now_iso = _utc_now().isoformat()
        revoked_fps = sorted(state["peers"].keys())
        for fp in revoked_fps:
            state["revoked"][fp] = {"revoked_at": now_iso, "reason": revoke_reason}
        state["peers"] = {}

        prev_identity = state.get("identity")
        if isinstance(prev_identity, dict) and isinstance(
            prev_identity.get("fingerprint_hex"), str
        ):
            old_fp = prev_identity["fingerprint_hex"]
            state["retired_identities"].append(old_fp)
            state["revoked"][old_fp] = {"revoked_at": now_iso, "reason": revoke_reason}
        state["identity"] = None
        self._save_state(state)

        for path in (self._key_path(), self._cert_path()):
            if os.path.lexists(path):
                lst = os.lstat(path)
                _validate_file_stat(path, lst)
                path.unlink()

        for fp in revoked_fps:
            self._notify_revoked(fp)
        return revoked_fps


async def perform_client_cert_renewal(
    conn: WsConnection,
    client_store: CertStore,
    common_name: str,
    *,
    server_fingerprint: str,
    validity_days: int = CERT_VALIDITY_DAYS,
    confirm_renewal: Callable[[str, str], bool] | None = None,
    timeout: float = 10.0,
    now: datetime | None = None,
) -> IdentityInfo:
    """Renew the client identity over an existing authenticated mTLS WebSocket session.

    Steps:
    1. Verify the active TLS peer matches ``server_fingerprint``.
    2. Generate a replacement keypair/cert and verify key-to-cert match locally.
    3. Send ``renew_request`` and wait for mutual confirmation (``renew_prepare``).
    4. Optionally invoke ``confirm_renewal(old_fp, new_fp)`` and send ``renew_ack``.
    5. Commit the replacement identity only after ``renew_committed`` from the server.
    """
    server_der = conn.peer_cert_der()
    if server_der is None:
        raise CertStoreError("Active connection has no authenticated server certificate")
    client_store.verify_peer_cert(server_der, expected_fingerprint=server_fingerprint, now=now)

    current = client_store.load_identity()
    if not is_renewal_due(current.not_after, now):
        raise CertStoreError("Certificate renewal is not due yet")
    candidate = client_store.prepare_renewal_candidate(common_name, validity_days=validity_days)

    await conn.send_text(
        json.dumps(
            {
                "type": "renew_request",
                "old_fingerprint": current.fingerprint_hex,
                "new_fingerprint": candidate.fingerprint_hex,
                "new_cert_pem": candidate.cert_pem.decode("ascii"),
            }
        )
    )

    prepare_msg = json.loads(await conn.recv_text(timeout=timeout))
    if not isinstance(prepare_msg, dict) or prepare_msg.get("type") != "renew_prepare":
        raise CertStoreError("Renewal rejected or unexpected response from server")
    if not prepare_msg.get("accepted"):
        raise CertStoreError(f"Renewal denied by server: {prepare_msg.get('reason', 'denied')}")

    resp_old = str(prepare_msg.get("old_fingerprint", ""))
    resp_new = str(prepare_msg.get("new_fingerprint", ""))
    confirm_nonce = str(prepare_msg.get("confirm_nonce", ""))
    if (
        not hmac.compare_digest(resp_old, current.fingerprint_hex)
        or not hmac.compare_digest(resp_new, candidate.fingerprint_hex)
        or len(confirm_nonce) < 16
    ):
        raise CertStoreError("Renewal confirmation binding mismatch")

    confirmed = (
        True
        if confirm_renewal is None
        else confirm_renewal(current.fingerprint_hex, candidate.fingerprint_hex)
    )
    await conn.send_text(
        json.dumps(
            {
                "type": "renew_ack",
                "confirm_nonce": confirm_nonce,
                "confirmed": bool(confirmed),
            }
        )
    )
    if not confirmed:
        raise CertStoreError("Renewal aborted by local confirmation callback")

    commit_msg = json.loads(await conn.recv_text(timeout=timeout))
    if (
        not isinstance(commit_msg, dict)
        or commit_msg.get("type") != "renew_committed"
        or not commit_msg.get("committed")
    ):
        raise CertStoreError("Server failed to commit certificate renewal")
    if not hmac.compare_digest(
        str(commit_msg.get("new_fingerprint", "")), candidate.fingerprint_hex
    ):
        raise CertStoreError("Server committed unexpected certificate fingerprint")

    return client_store.commit_identity_renewal(candidate, now=now)


async def handle_peer_cert_renewal(
    conn: WsConnection,
    server_store: CertStore,
    request_msg: dict[str, Any],
    *,
    confirm_renewal: Callable[[str, str], bool] | None = None,
    timeout: float = 10.0,
    now: datetime | None = None,
) -> PeerRecord:
    """Server side of mutual client-certificate renewal over an authenticated mTLS channel."""
    peer_der = conn.peer_cert_der()
    if peer_der is None:
        raise CertStoreError("Active connection has no authenticated client certificate")
    old_fp = server_store.verify_peer_cert(peer_der, now=now)

    if not is_renewal_due(cert_validity_window(peer_der)[1], now):
        await conn.send_text(
            json.dumps({"type": "renew_prepare", "accepted": False, "reason": "not_due"})
        )
        raise CertStoreError("Renewal requested before the renewal window")

    claimed_old = str(request_msg.get("old_fingerprint", ""))
    claimed_new = str(request_msg.get("new_fingerprint", ""))
    new_cert_pem_raw = request_msg.get("new_cert_pem")
    if not isinstance(new_cert_pem_raw, str) or not hmac.compare_digest(claimed_old, old_fp):
        await conn.send_text(
            json.dumps({"type": "renew_prepare", "accepted": False, "reason": "identity_mismatch"})
        )
        raise PinMismatchError("Renewal old_fingerprint does not match authenticated TLS peer")

    new_cert_pem = new_cert_pem_raw.encode("ascii")
    try:
        actual_new_fp = cert_fingerprint_sha256(new_cert_pem)
    except (ValueError, TypeError) as exc:
        await conn.send_text(
            json.dumps({"type": "renew_prepare", "accepted": False, "reason": "invalid_cert"})
        )
        raise CertStoreError(f"Invalid renewal certificate: {exc}") from exc

    if not hmac.compare_digest(actual_new_fp, claimed_new) or hmac.compare_digest(
        actual_new_fp, old_fp
    ):
        await conn.send_text(
            json.dumps({"type": "renew_prepare", "accepted": False, "reason": "fingerprint_error"})
        )
        raise PinMismatchError("Renewal certificate fingerprint mismatch")

    if not is_cert_valid(new_cert_pem, now=now):
        await conn.send_text(
            json.dumps({"type": "renew_prepare", "accepted": False, "reason": "cert_invalid"})
        )
        raise CertificateExpiredError("Renewal certificate is expired or not yet valid")

    if exceeds_max_validity(new_cert_pem):
        await conn.send_text(
            json.dumps({"type": "renew_prepare", "accepted": False, "reason": "cert_lifetime"})
        )
        raise CertStoreError("Renewal certificate is valid for more than one year")

    if server_store.is_revoked(actual_new_fp):
        await conn.send_text(
            json.dumps({"type": "renew_prepare", "accepted": False, "reason": "cert_revoked"})
        )
        raise CertificateRevokedError("Renewal certificate is revoked")

    accepted = True if confirm_renewal is None else confirm_renewal(old_fp, actual_new_fp)
    if not accepted:
        await conn.send_text(
            json.dumps({"type": "renew_prepare", "accepted": False, "reason": "rejected"})
        )
        raise CertStoreError("Renewal rejected by server confirmation policy")

    confirm_nonce = secrets.token_urlsafe(24)
    await conn.send_text(
        json.dumps(
            {
                "type": "renew_prepare",
                "accepted": True,
                "old_fingerprint": old_fp,
                "new_fingerprint": actual_new_fp,
                "confirm_nonce": confirm_nonce,
            }
        )
    )

    ack_msg = json.loads(await conn.recv_text(timeout=timeout))
    if (
        not isinstance(ack_msg, dict)
        or ack_msg.get("type") != "renew_ack"
        or not ack_msg.get("confirmed")
        or not hmac.compare_digest(str(ack_msg.get("confirm_nonce", "")), confirm_nonce)
    ):
        raise CertStoreError("Client did not confirm renewal nonce")

    record = server_store.rotate_peer_pin(
        old_fp,
        new_cert_pem,
        now=now,
        notify_revocation=False,
    )
    await conn.send_text(
        json.dumps(
            {
                "type": "renew_committed",
                "committed": True,
                "old_fingerprint": old_fp,
                "new_fingerprint": record.fingerprint_hex,
            }
        )
    )
    return record
