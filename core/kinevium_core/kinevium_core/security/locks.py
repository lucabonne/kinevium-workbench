"""Interprocess workspace writer coordination using ``fcntl.flock``.

Design references: §4.4, D42, D67.

Canonicalizes paths via ``os.path.realpath`` and resolves shared Git common
directories purely in Python (reading ``.git`` ``gitdir:`` and ``commondir``
files — never spawning ``git``). Path aliases and linked worktrees sharing a
single Git common directory contend on the exact same lock file stored outside
the workspace under a private ``0700`` directory.
"""

from __future__ import annotations

import errno
import fcntl
import hashlib
import os
import stat
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from types import TracebackType

from pydantic import BaseModel, ConfigDict, ValidationError

_MAX_GIT_POINTER_BYTES = 64 * 1024
_MAX_LOCK_METADATA_BYTES = 64 * 1024


class LockMetadata(BaseModel):
    """Metadata written inside an active writer lock file."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    pid: int
    checkout_id: str | None = None
    actor: str
    operation_id: str
    started_at: datetime
    canonical_resource: str


class StaleLockReport(BaseModel):
    """Inspection result for a potentially stale writer lock."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    lock_path: Path
    canonical_resource: str
    exists: bool
    is_held: bool
    is_stale: bool
    pid_alive: bool | None = None
    metadata: LockMetadata | None = None
    requires_reconciliation: bool = False
    cleared: bool = False


class WorkspaceBusyError(RuntimeError):
    """Raised when another writer already holds the canonical resource lock."""

    def __init__(self, canonical_resource: str, active_lock: LockMetadata | None) -> None:
        self.canonical_resource = canonical_resource
        self.active_lock = active_lock
        self.active_actor = active_lock.actor if active_lock is not None else "unknown"
        self.active_operation_id = (
            active_lock.operation_id if active_lock is not None else "unknown"
        )
        self.active_pid = active_lock.pid if active_lock is not None else None
        super().__init__(
            f"Workspace resource {canonical_resource!r} is locked by "
            f"actor={self.active_actor!r} operation_id={self.active_operation_id!r} "
            f"pid={self.active_pid}"
        )


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _is_within(child: Path, parent: Path) -> bool:
    try:
        child.relative_to(parent)
    except ValueError:
        return False
    return True


def _read_bounded_text(path: Path, max_bytes: int = _MAX_GIT_POINTER_BYTES) -> str:
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags)
    try:
        chunks: list[bytes] = []
        total = 0
        while True:
            chunk = os.read(fd, 8192)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                raise ValueError(f"File exceeds bounded read limit: {path}")
            chunks.append(chunk)
    finally:
        os.close(fd)
    return b"".join(chunks).decode("utf-8", errors="strict")


def _resolve_git_common_dir(real_path: Path) -> tuple[Path, Path] | None:
    """Return ``(worktree_root, git_common_dir)`` using pure-Python file reads.

    Supports regular repositories (``.git/`` directory) and linked worktrees
    (``.git`` file with ``gitdir:`` and optional ``commondir`` pointer).
    """
    start = real_path if real_path.is_dir() or not real_path.exists() else real_path.parent
    for candidate in (start, *start.parents):
        dot_git = candidate / ".git"
        if not (dot_git.exists() or dot_git.is_symlink()):
            continue

        if dot_git.is_dir():
            git_dir = Path(os.path.realpath(os.fspath(dot_git)))
        elif dot_git.is_file():
            try:
                content = _read_bounded_text(dot_git)
            except (OSError, UnicodeDecodeError, ValueError):
                return None
            gitdir_value: str | None = None
            for line in content.splitlines():
                if line.startswith("gitdir:"):
                    gitdir_value = line[len("gitdir:") :].strip()
                    break
            if not gitdir_value:
                return None
            raw_gitdir = Path(gitdir_value)
            resolved_gitdir = raw_gitdir if raw_gitdir.is_absolute() else candidate / raw_gitdir
            git_dir = Path(os.path.realpath(os.fspath(resolved_gitdir)))
        else:
            continue

        commondir_file = git_dir / "commondir"
        if commondir_file.is_file():
            try:
                common_raw = _read_bounded_text(commondir_file).strip()
            except (OSError, UnicodeDecodeError, ValueError):
                return None
            if common_raw:
                common_path = Path(common_raw)
                resolved_common = (
                    common_path if common_path.is_absolute() else git_dir / common_path
                )
                common_dir = Path(os.path.realpath(os.fspath(resolved_common)))
            else:
                common_dir = git_dir
        else:
            common_dir = git_dir

        if common_dir.is_dir():
            return candidate, common_dir
        return None
    return None


def resolve_canonical_lock_key(resource_path: Path) -> tuple[str, Path | None]:
    """Resolve the canonical lock resource key and enclosing workspace root (if Git)."""
    real_path = Path(os.path.realpath(os.fspath(resource_path)))
    git_info = _resolve_git_common_dir(real_path)
    if git_info is not None:
        worktree_root, common_dir = git_info
        st = os.stat(common_dir)
        return f"git-common:{st.st_dev}:{st.st_ino}:{os.fspath(common_dir)}", worktree_root

    if real_path.exists():
        st = os.stat(real_path)
        return f"path:{st.st_dev}:{st.st_ino}:{os.fspath(real_path)}", real_path
    return f"path:{os.fspath(real_path)}", None


def _ensure_lock_store_dir(lock_store_dir: Path, workspace_root: Path | None) -> Path:
    if lock_store_dir.is_symlink():
        raise ValueError(f"lock_store_dir must not be a symlink: {lock_store_dir}")
    if not lock_store_dir.exists():
        lock_store_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    if lock_store_dir.is_symlink():
        raise ValueError(f"lock_store_dir must not be a symlink: {lock_store_dir}")

    st = os.lstat(lock_store_dir)
    if not stat.S_ISDIR(st.st_mode):
        raise ValueError(f"lock_store_dir is not a directory: {lock_store_dir}")
    if st.st_uid != os.getuid():
        raise PermissionError(f"lock_store_dir must be owned by current user: {lock_store_dir}")
    if stat.S_IMODE(st.st_mode) & 0o077:
        os.chmod(lock_store_dir, 0o700)

    real_store = Path(os.path.realpath(os.fspath(lock_store_dir)))
    if workspace_root is not None and _is_within(real_store, workspace_root):
        raise ValueError("lock_store_dir must not be located inside the workspace")
    if ".kinevium" in real_store.parts:
        raise ValueError("lock_store_dir must not be located inside a .kinevium directory")
    return real_store


def _lock_file_path(lock_store_dir: Path, canonical_resource: str) -> Path:
    digest = hashlib.sha256(canonical_resource.encode("utf-8")).hexdigest()
    return lock_store_dir / f"{digest}.lock"


def _read_lock_metadata_fd(fd: int) -> LockMetadata | None:
    os.lseek(fd, 0, os.SEEK_SET)
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = os.read(fd, 8192)
        if not chunk:
            break
        total += len(chunk)
        if total > _MAX_LOCK_METADATA_BYTES:
            return None
        chunks.append(chunk)
    raw = b"".join(chunks).strip()
    if not raw:
        return None
    try:
        return LockMetadata.model_validate_json(raw)
    except (ValidationError, ValueError):
        return None


class StaleLockError(RuntimeError):
    """Raised when a crashed writer left metadata that was not reconciled yet."""

    def __init__(self, canonical_resource: str, stale_lock: LockMetadata) -> None:
        self.canonical_resource = canonical_resource
        self.stale_lock = stale_lock
        super().__init__(
            f"Workspace resource {canonical_resource!r} was left locked by "
            f"actor={stale_lock.actor!r} operation_id={stale_lock.operation_id!r} "
            f"pid={stale_lock.pid}; reconcile it with inspect_stale_lock() first"
        )


def _write_lock_metadata_fd(fd: int, metadata: LockMetadata) -> None:
    payload = metadata.model_dump_json().encode("utf-8")
    os.ftruncate(fd, 0)
    os.lseek(fd, 0, os.SEEK_SET)
    view = memoryview(payload)
    written = 0
    while written < len(view):
        written += os.write(fd, view[written:])
    os.fsync(fd)


def _is_pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _is_would_block(exc: OSError) -> bool:
    return exc.errno in (errno.EAGAIN, errno.EACCES)


class WorkspaceWriterLock:
    """Non-blocking interprocess exclusive lock keyed by canonical resource identity."""

    def __init__(
        self,
        resource_path: Path,
        lock_store_dir: Path,
        actor: str,
        operation_id: str,
        *,
        checkout_id: str | None = None,
    ) -> None:
        if not actor:
            raise ValueError("actor must be non-empty")
        if not operation_id:
            raise ValueError("operation_id must be non-empty")

        canonical_resource, enclosing_root = resolve_canonical_lock_key(resource_path)
        self._store_dir = _ensure_lock_store_dir(lock_store_dir, enclosing_root)
        self._canonical_resource = canonical_resource
        self._lock_path = _lock_file_path(self._store_dir, canonical_resource)
        self._actor = actor
        self._operation_id = operation_id
        self._checkout_id = checkout_id
        self._fd: int | None = None
        self._metadata: LockMetadata | None = None

    @property
    def canonical_resource(self) -> str:
        return self._canonical_resource

    @property
    def lock_path(self) -> Path:
        return self._lock_path

    @property
    def metadata(self) -> LockMetadata | None:
        return self._metadata

    @property
    def is_held(self) -> bool:
        return self._fd is not None

    def acquire(self) -> LockMetadata:
        """Acquire the exclusive lock without blocking.

        Raises ``WorkspaceBusyError`` while another writer holds it, and ``StaleLockError`` when
        a writer ended without releasing it: its operation must be reconciled first (D42).
        """
        if self._fd is not None:
            raise RuntimeError("Lock instance is already held")

        flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(self._lock_path, flags, 0o600)
        try:
            os.fchmod(fd, 0o600)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                if _is_would_block(exc):
                    active = _read_lock_metadata_fd(fd)
                    raise WorkspaceBusyError(self._canonical_resource, active) from exc
                raise

            # Unreadable content means a crash while acquiring, before any operation started.
            leftover = _read_lock_metadata_fd(fd)
            if leftover is not None:
                raise StaleLockError(self._canonical_resource, leftover)

            metadata = LockMetadata(
                pid=os.getpid(),
                checkout_id=self._checkout_id,
                actor=self._actor,
                operation_id=self._operation_id,
                started_at=_utc_now(),
                canonical_resource=self._canonical_resource,
            )
            _write_lock_metadata_fd(fd, metadata)
        except BaseException:
            os.close(fd)
            raise

        self._fd = fd
        self._metadata = metadata
        return metadata

    def release(self) -> None:
        """Clear lock metadata and release the underlying ``flock`` descriptor."""
        fd = self._fd
        if fd is None:
            return
        self._fd = None
        self._metadata = None
        try:
            os.ftruncate(fd, 0)
            os.fsync(fd)
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)

    def __enter__(self) -> WorkspaceWriterLock:
        self.acquire()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        self.release()


def inspect_stale_lock(
    resource_path: Path,
    lock_store_dir: Path,
    *,
    reconcile_callback: Callable[[LockMetadata], bool] | None = None,
) -> StaleLockReport:
    """Inspect a lock file for stale metadata without blindly stealing it.

    A stale lock (unheld ``flock`` with leftover metadata) is never cleared
    automatically. Clearing happens only when ``reconcile_callback`` is supplied,
    and it explicitly returns ``True`` confirming journal and workspace state
    reconciliation. The free ``flock`` already proves that the writer ended;
    ``pid_alive`` is informative only, because the system can reuse a PID.
    """
    canonical_resource, enclosing_root = resolve_canonical_lock_key(resource_path)
    store_dir = _ensure_lock_store_dir(lock_store_dir, enclosing_root)
    lock_path = _lock_file_path(store_dir, canonical_resource)

    if not lock_path.exists():
        return StaleLockReport(
            lock_path=lock_path,
            canonical_resource=canonical_resource,
            exists=False,
            is_held=False,
            is_stale=False,
        )

    flags = os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(lock_path, flags)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if _is_would_block(exc):
                meta = _read_lock_metadata_fd(fd)
                return StaleLockReport(
                    lock_path=lock_path,
                    canonical_resource=canonical_resource,
                    exists=True,
                    is_held=True,
                    is_stale=False,
                    pid_alive=_is_pid_alive(meta.pid) if meta is not None else None,
                    metadata=meta,
                )
            raise

        try:
            meta = _read_lock_metadata_fd(fd)
            if meta is None:
                return StaleLockReport(
                    lock_path=lock_path,
                    canonical_resource=canonical_resource,
                    exists=True,
                    is_held=False,
                    is_stale=False,
                )

            pid_alive = _is_pid_alive(meta.pid)
            cleared = False
            if reconcile_callback is not None and reconcile_callback(meta):
                os.ftruncate(fd, 0)
                os.fsync(fd)
                cleared = True

            return StaleLockReport(
                lock_path=lock_path,
                canonical_resource=canonical_resource,
                exists=True,
                is_held=False,
                is_stale=not cleared,
                pid_alive=pid_alive,
                metadata=meta,
                requires_reconciliation=not cleared,
                cleared=cleared,
            )
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)
