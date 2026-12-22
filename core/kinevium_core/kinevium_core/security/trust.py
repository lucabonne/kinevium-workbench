"""Local workspace identity, trust states, and revocation store.

Design references: §5.1.1, §6.1, D47, D67.

Trust is strictly local user policy keyed by ``CheckoutId`` inside a private
``0700``/``0600`` store outside any workspace. Portable files such as
``.kinevium/`` are never consulted for trust decisions.
"""

from __future__ import annotations

import ctypes
import fcntl
import hashlib
import os
import secrets
import stat
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError

TrustState = Literal["untrusted", "trusted", "trusted_with_integrations"]

VALID_TRUST_STATES: frozenset[str] = frozenset(
    {"untrusted", "trusted", "trusted_with_integrations"}
)

UNTRUSTED_ALLOWED_OPERATIONS: frozenset[str] = frozenset(
    {
        "inspect",
        "static_index",
        "preview",
        "hardened_git_read",
    }
)

# Per §5.1.1 plain "Trusted" lets the user *explicitly request* scoped build/test, approved
# launch evaluation and, once trusted, "normal Git behaviour (including the user's own hooks)
# ... to explicitly requested operations only"; "Trusted with integrations" adds only opted-in
# MCP clients. This gate is therefore a trust-level check, not consent: nothing runs
# automatically. Callers must still obtain explicit per-operation approval (see
# ``kinevium_core.security.workspace.WorkspaceSecurity.run_launch_eval``).
TRUSTED_ALLOWED_OPERATIONS: frozenset[str] = UNTRUSTED_ALLOWED_OPERATIONS | frozenset(
    {
        "build",
        "test",
        "git_hook",
        "plugin",
        "launch_eval",
        "shell_command",
        "explicit_human_op",
    }
)

TRUSTED_WITH_INTEGRATIONS_ALLOWED_OPERATIONS: frozenset[str] = (
    TRUSTED_ALLOWED_OPERATIONS | frozenset({"mcp_access"})
)

_SALT_FILENAME = "checkout_salt"
_TRUST_STORE_FILENAME = "trust.json"
_TRUST_LOCK_FILENAME = "trust.lock"
_SALT_BYTES = 32
_MAX_STORE_BYTES = 4 * 1024 * 1024  # 4 MiB safety bound

# statx(2), which the Python standard library does not expose.
_AT_EMPTY_PATH = 0x1000
_STATX_BTIME = 0x800
_STATX_STRUCT_BYTES = 256
_STATX_BTIME_OFFSET = 0x50
# Stands in for a missing birth time: trust then lasts for this process only.
_PROCESS_NONCE = secrets.token_hex(16)


class TrustViolationError(PermissionError):
    """Raised when an operation is forbidden by the workspace trust state."""


class TrustRecord(BaseModel):
    """Local trust decision bound to a single ``CheckoutId``."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    checkout_id: str
    state: TrustState
    updated_at: datetime
    updated_by: str
    reason: str | None = None


class _TrustStoreDocument(BaseModel):
    """On-disk versioned JSON container for ``LocalTrustStore``."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    version: Literal[1] = 1
    records: dict[str, TrustRecord] = {}


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _is_within(child: Path, parent: Path) -> bool:
    try:
        child.relative_to(parent)
    except ValueError:
        return False
    return True


def _ensure_private_store_dir(local_store_dir: Path, forbidden_root: Path | None = None) -> Path:
    """Create and validate a local ``0700`` store directory outside workspace roots."""
    if local_store_dir.is_symlink():
        raise ValueError(f"local_store_dir must not be a symlink: {local_store_dir}")

    if not local_store_dir.exists():
        local_store_dir.mkdir(parents=True, exist_ok=True, mode=0o700)

    if local_store_dir.is_symlink():
        raise ValueError(f"local_store_dir must not be a symlink: {local_store_dir}")

    real_store = Path(os.path.realpath(os.fspath(local_store_dir)))
    st = os.lstat(local_store_dir)
    if not stat.S_ISDIR(st.st_mode):
        raise ValueError(f"local_store_dir is not a directory: {local_store_dir}")
    if st.st_uid != os.getuid():
        raise PermissionError(f"local_store_dir must be owned by current user: {local_store_dir}")
    if stat.S_IMODE(st.st_mode) & 0o077:
        os.chmod(local_store_dir, 0o700)

    if forbidden_root is not None:
        real_workspace = Path(os.path.realpath(os.fspath(forbidden_root)))
        if _is_within(real_store, real_workspace):
            raise ValueError("local_store_dir must not be located inside the workspace")

    if ".kinevium" in real_store.parts:
        raise ValueError("local_store_dir must not be located inside a .kinevium directory")

    return real_store


def _read_private_file(path: Path, *, max_bytes: int) -> bytes:
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise ValueError(f"Expected regular file in local store: {path.name}")
        if st.st_uid != os.getuid():
            raise PermissionError(f"Local store file owned by unexpected user: {path.name}")
        if stat.S_IMODE(st.st_mode) & 0o077:
            os.fchmod(fd, 0o600)
        chunks: list[bytes] = []
        total = 0
        while True:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                raise ValueError(f"Local store file exceeds maximum size: {path.name}")
            chunks.append(chunk)
        return b"".join(chunks)
    finally:
        os.close(fd)


def _atomic_write_private(path: Path, payload: bytes) -> None:
    """Write ``payload`` atomically with ``0600`` permissions inside ``path.parent``."""
    if path.is_symlink():
        raise ValueError(f"Refusing to overwrite symlink in local store: {path.name}")
    tmp_name = f".{path.name}.{secrets.token_hex(8)}.tmp"
    tmp_path = path.parent / tmp_name
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(tmp_path, flags, 0o600)
    try:
        os.fchmod(fd, 0o600)
        view = memoryview(payload)
        written = 0
        while written < len(view):
            written += os.write(fd, view[written:])
        os.fsync(fd)
    except BaseException:
        os.close(fd)
        tmp_path.unlink(missing_ok=True)
        raise
    else:
        os.close(fd)
    os.replace(tmp_path, path)


def _load_or_create_salt(store_dir: Path) -> bytes:
    salt_path = store_dir / _SALT_FILENAME
    if salt_path.exists() or salt_path.is_symlink():
        raw = _read_private_file(salt_path, max_bytes=1024).strip()
        try:
            salt = bytes.fromhex(raw.decode("ascii"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise ValueError("Corrupted checkout salt in local store") from exc
        if len(salt) < _SALT_BYTES:
            raise ValueError("Checkout salt in local store is too short")
        return salt

    new_salt = secrets.token_bytes(_SALT_BYTES)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(salt_path, flags, 0o600)
    except FileExistsError:
        raw = _read_private_file(salt_path, max_bytes=1024).strip()
        return bytes.fromhex(raw.decode("ascii"))
    try:
        os.fchmod(fd, 0o600)
        os.write(fd, new_salt.hex().encode("ascii"))
        os.fsync(fd)
    finally:
        os.close(fd)
    return new_salt


def _directory_birth_time(fd: int) -> str | None:
    """Return the creation time of an open directory, or None if it is not recorded."""
    statx = getattr(ctypes.CDLL(None, use_errno=True), "statx", None)
    if statx is None:
        return None
    buf = ctypes.create_string_buffer(_STATX_STRUCT_BYTES)
    if statx(fd, b"", _AT_EMPTY_PATH, _STATX_BTIME, buf) != 0:
        return None
    if not ctypes.c_uint32.from_buffer(buf, 0).value & _STATX_BTIME:
        return None
    seconds = ctypes.c_int64.from_buffer(buf, _STATX_BTIME_OFFSET).value
    nanoseconds = ctypes.c_uint32.from_buffer(buf, _STATX_BTIME_OFFSET + 8).value
    return f"{seconds}.{nanoseconds:09d}"


def derive_checkout_id(workspace_root: Path, local_store_dir: Path) -> str:
    """Derive a local ``CheckoutId`` from physical directory identity and local salt.

    Canonicalizes ``workspace_root`` via ``os.path.realpath`` and hashes
    ``(st_dev, st_ino, birth time)`` together with a persistent random salt stored in
    ``0700``/``0600`` under ``local_store_dir`` (never inside the workspace).
    Filesystems reuse inode numbers, so the birth time is what separates a directory from
    one that later replaces it. Where a filesystem records none, the identity (and so any
    trust) is only valid within the current process.
    Path aliases resolving to the same physical directory share the exact same
    ``CheckoutId``, while clones or copies receive a distinct identity.
    """
    real_root = os.path.realpath(os.fspath(workspace_root))
    try:
        fd = os.open(real_root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except NotADirectoryError as exc:
        raise ValueError(f"workspace_root is not an existing directory: {workspace_root}") from exc
    try:
        st = os.fstat(fd)
        birth_time = _directory_birth_time(fd) or f"process:{_PROCESS_NONCE}"
    finally:
        os.close(fd)

    store_dir = _ensure_private_store_dir(local_store_dir, forbidden_root=Path(real_root))
    salt = _load_or_create_salt(store_dir)
    identity_bytes = f"{st.st_dev}:{st.st_ino}:{birth_time}".encode()
    digest = hashlib.sha256(salt + b"\x00" + identity_bytes).hexdigest()
    return f"chk_{digest}"


def assert_operation_allowed(trust_state: TrustState, operation: str) -> None:
    """Enforce workspace trust-state boundaries for ``operation``.

    This gate only checks trust level. Passing it does not grant filesystem,
    credential, network, AI, or hardware permissions.
    """
    if trust_state == "untrusted":
        allowed = UNTRUSTED_ALLOWED_OPERATIONS
    elif trust_state == "trusted":
        allowed = TRUSTED_ALLOWED_OPERATIONS
    elif trust_state == "trusted_with_integrations":
        allowed = TRUSTED_WITH_INTEGRATIONS_ALLOWED_OPERATIONS
    else:
        raise TrustViolationError(f"Unknown workspace trust state: {trust_state!r}")

    if operation not in allowed:
        raise TrustViolationError(
            f"Operation {operation!r} is not permitted in trust state {trust_state!r}"
        )


class LocalTrustStore:
    """Persistent local trust decision store keyed by ``CheckoutId``."""

    def __init__(
        self,
        local_store_dir: Path,
        *,
        on_revoke: Callable[[str], None] | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._store_dir = _ensure_private_store_dir(local_store_dir)
        self._store_path = self._store_dir / _TRUST_STORE_FILENAME
        self._clock = clock or _utc_now
        self._revocation_callbacks: list[Callable[[str], None]] = []
        if on_revoke is not None:
            self._revocation_callbacks.append(on_revoke)

    @property
    def store_dir(self) -> Path:
        return self._store_dir

    def register_revocation_callback(self, callback: Callable[[str], None]) -> None:
        """Register a callback invoked with ``checkout_id`` on trust revocation."""
        self._revocation_callbacks.append(callback)

    @contextmanager
    def _locked(self) -> Iterator[None]:
        """Serialise read-modify-write across processes, so no decision is lost."""
        flags = os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC
        fd = os.open(self._store_dir / _TRUST_LOCK_FILENAME, flags, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)

    def _load(self) -> dict[str, TrustRecord]:
        if not (self._store_path.exists() or self._store_path.is_symlink()):
            return {}
        raw = _read_private_file(self._store_path, max_bytes=_MAX_STORE_BYTES)
        try:
            doc = _TrustStoreDocument.model_validate_json(raw)
        except ValidationError as exc:
            raise ValueError("Corrupted local trust store") from exc
        return dict(doc.records)

    def _save(self, records: dict[str, TrustRecord]) -> None:
        doc = _TrustStoreDocument(records=records)
        payload = doc.model_dump_json(indent=2).encode("utf-8")
        _atomic_write_private(self._store_path, payload)

    def _notify_revoked(self, checkout_id: str) -> None:
        for callback in list(self._revocation_callbacks):
            callback(checkout_id)

    def get_record(self, checkout_id: str) -> TrustRecord | None:
        """Return the stored trust record for ``checkout_id``, or ``None``."""
        return self._load().get(checkout_id)

    def get_state(self, checkout_id: str) -> TrustState:
        """Return the local trust state for ``checkout_id`` (defaults to ``untrusted``)."""
        record = self.get_record(checkout_id)
        if record is None:
            return "untrusted"
        return record.state

    def get_workspace_trust(self, workspace_root: Path) -> tuple[str, TrustState]:
        """Derive ``CheckoutId`` for ``workspace_root`` and return ``(checkout_id, state)``."""
        checkout_id = derive_checkout_id(workspace_root, self._store_dir)
        return checkout_id, self.get_state(checkout_id)

    def set_state(
        self,
        checkout_id: str,
        state: TrustState,
        *,
        actor: str,
        reason: str | None = None,
        actor_is_ai: bool = False,
    ) -> TrustRecord:
        """Persist a local trust decision for ``checkout_id``."""
        if actor_is_ai:
            raise PermissionError("AI clients cannot modify workspace trust state")
        if not checkout_id:
            raise ValueError("checkout_id must be non-empty")
        if not actor:
            raise ValueError("actor must be non-empty")
        if state not in VALID_TRUST_STATES:
            raise ValueError(f"Invalid trust state: {state!r}")

        record = TrustRecord(
            checkout_id=checkout_id,
            state=state,
            updated_at=self._clock(),
            updated_by=actor,
            reason=reason,
        )
        with self._locked():
            records = self._load()
            previous = records.get(checkout_id)
            records[checkout_id] = record
            self._save(records)

        if state == "untrusted" or (
            previous is not None
            and previous.state == "trusted_with_integrations"
            and state != "trusted_with_integrations"
        ):
            self._notify_revoked(checkout_id)
        return record

    def revoke(
        self,
        checkout_id: str,
        *,
        actor: str = "user",
        reason: str | None = "revoked",
    ) -> TrustRecord:
        """Reset ``checkout_id`` to ``untrusted`` and cancel pending grants/approvals."""
        if not checkout_id:
            raise ValueError("checkout_id must be non-empty")
        if not actor:
            raise ValueError("actor must be non-empty")

        record = TrustRecord(
            checkout_id=checkout_id,
            state="untrusted",
            updated_at=self._clock(),
            updated_by=actor,
            reason=reason,
        )
        with self._locked():
            records = self._load()
            records[checkout_id] = record
            self._save(records)
        self._notify_revoked(checkout_id)
        return record
