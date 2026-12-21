"""Append-only operation journal (Phase 0 prototype; design §8.5, §12, D70).

One JSON object per line, ``fsync``'d before the caller continues, in a ``0600``
file inside a directory the caller supplies. State is rebuilt by replaying the
file. Design §8.5 names SQLite for the product journal; this prototype only
proves the state machine and the "never repeat a mutation" rule.

Only non-secret identifiers and digests belong here: callers must not put
tokens, nonces or raw arguments into ``binding``.
"""

from __future__ import annotations

import fcntl
import json
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from types import MappingProxyType
from typing import Any, Final, Literal, get_args

OperationState = Literal[
    "requested", "dispatched", "acknowledged", "succeeded", "failed", "unknown"
]

JOURNAL_FILENAME: Final[str] = "operations.jsonl"

_TRANSITIONS: Final[Mapping[str, frozenset[str]]] = {
    "requested": frozenset({"dispatched", "failed"}),
    "dispatched": frozenset({"acknowledged", "succeeded", "failed", "unknown"}),
    "acknowledged": frozenset({"succeeded", "failed", "unknown"}),
    "unknown": frozenset({"succeeded", "failed"}),
    "succeeded": frozenset(),
    "failed": frozenset(),
}
_UNRESOLVED: Final[frozenset[str]] = frozenset(
    {"requested", "dispatched", "acknowledged", "unknown"}
)
_OPERATION_ID_RE: Final[re.Pattern[str]] = re.compile(r"[A-Za-z0-9._:-]{1,128}")


class JournalError(RuntimeError):
    """The journal cannot be trusted or written; no operation may proceed."""


class DuplicateOperationError(ValueError):
    """The operation ID is already journalled and can never be used again."""


@dataclass(frozen=True)
class OperationRecord:
    """Current view of one operation, rebuilt from its journal lines."""

    operation_id: str
    state: OperationState
    binding: Mapping[str, str]
    reason: str | None = None
    verified_by: str | None = None

    @property
    def blocking(self) -> bool:
        """True while the outcome is open and no operator has verified the real state."""
        return self.state in _UNRESOLVED and self.verified_by is None


class OperationJournal:
    """Single-writer durable journal. Opening it never executes or sends anything."""

    def __init__(self, directory: Path) -> None:
        self.path = directory / JOURNAL_FILENAME
        self._records: dict[str, OperationRecord] = {}
        self._broken = False
        flags = os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_CLOEXEC | os.O_NOFOLLOW
        self._fd = os.open(self.path, flags, 0o600)
        try:
            os.fchmod(self._fd, 0o600)
            try:
                fcntl.flock(self._fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise JournalError("Operation journal is already open by another writer") from exc
            _fsync_directory(directory)
            self._load()
            self._recover()
        except BaseException:
            self.close()
            raise

    def close(self) -> None:
        if self._fd >= 0:
            os.close(self._fd)
            self._fd = -1

    def get(self, operation_id: str) -> OperationRecord | None:
        return self._records.get(operation_id)

    def records(self) -> list[OperationRecord]:
        return list(self._records.values())

    def create(self, operation_id: str, binding: Mapping[str, str]) -> OperationRecord:
        """Journal a new ``requested`` operation; an ID is accepted only once, ever."""
        if not _OPERATION_ID_RE.fullmatch(operation_id):
            raise ValueError("operation_id must be 1-128 characters of [A-Za-z0-9._:-]")
        if operation_id in self._records:
            raise DuplicateOperationError(f"Operation {operation_id!r} is already journalled")
        self._append({"operation_id": operation_id, "state": "requested", "binding": dict(binding)})
        return self._records[operation_id]

    def transition(
        self, operation_id: str, state: OperationState, *, reason: str | None = None
    ) -> OperationRecord:
        record = self._require(operation_id)
        if state not in _TRANSITIONS[record.state]:
            raise JournalError(f"Illegal transition {record.state} -> {state}")
        self._append({"operation_id": operation_id, "state": state, "reason": reason})
        return self._records[operation_id]

    def record_verification(self, operation_id: str, verified_by: str) -> OperationRecord:
        """Note that a human checked the real state; the outcome stays ``unknown``."""
        record = self._require(operation_id)
        if record.state != "unknown" or not verified_by:
            raise JournalError("Only an unknown operation can be verified, by a named operator")
        self._append({"operation_id": operation_id, "state": "unknown", "verified_by": verified_by})
        return self._records[operation_id]

    def _require(self, operation_id: str) -> OperationRecord:
        record = self._records.get(operation_id)
        if record is None:
            raise JournalError(f"Unknown operation_id: {operation_id!r}")
        return record

    def _append(self, entry: dict[str, Any]) -> None:
        if self._broken or self._fd < 0:
            raise JournalError("Operation journal is not writable")
        data = (json.dumps(entry, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
        try:
            view = memoryview(data)
            while view:
                view = view[os.write(self._fd, view) :]
            os.fsync(self._fd)
        except OSError:
            self._broken = True  # a partial line must not be followed by more appends
            raise
        self._apply(entry)

    def _apply(self, entry: Mapping[str, Any]) -> None:
        operation_id, state = entry["operation_id"], entry["state"]
        if state not in get_args(OperationState):
            raise ValueError("unknown state")
        record = self._records.get(operation_id)
        if record is None:
            if state != "requested":
                raise ValueError("operation does not start at requested")
            self._records[operation_id] = OperationRecord(
                operation_id, state, MappingProxyType(dict(entry["binding"]))
            )
        elif "verified_by" in entry and state == record.state == "unknown":
            self._records[operation_id] = replace(record, verified_by=entry["verified_by"])
        elif state in _TRANSITIONS[record.state]:
            self._records[operation_id] = replace(record, state=state, reason=entry.get("reason"))
        else:
            raise ValueError("illegal transition")

    def _load(self) -> None:
        with open(self._fd, "rb", closefd=False) as handle:
            handle.seek(0)
            data = handle.read()
        complete = data.rfind(b"\n") + 1
        for line in data[:complete].splitlines():
            try:
                self._apply(json.loads(line))
            except (ValueError, KeyError, TypeError) as exc:
                raise JournalError("Operation journal is corrupt") from exc
        if complete != len(data):
            # A torn final line was never fsync-confirmed, so nothing was sent on its strength.
            os.ftruncate(self._fd, complete)
            os.fsync(self._fd)

    def _recover(self) -> None:
        """Close out operations a previous process left open. Never re-sends."""
        for record in self.records():
            if record.state == "requested":
                self.transition(record.operation_id, "failed", reason="never_dispatched")
            elif record.state in {"dispatched", "acknowledged"}:
                self.transition(record.operation_id, "unknown", reason="process_restarted")


def _fsync_directory(directory: Path) -> None:
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
