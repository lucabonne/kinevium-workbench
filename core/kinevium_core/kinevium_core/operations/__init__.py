"""Operation journal and privileged dispatch (Phase 0 prototype; design §12, D70)."""

from __future__ import annotations

from kinevium_core.operations.dispatcher import (
    PrivilegedDispatcher,
    PrivilegedRequest,
    RemoteOutcome,
    RemoteTransport,
    TargetBlockedError,
    TransportLost,
    bound_args,
    new_operation_id,
)
from kinevium_core.operations.journal import (
    DuplicateOperationError,
    JournalError,
    OperationJournal,
    OperationRecord,
    OperationState,
)

__all__ = [
    "DuplicateOperationError",
    "JournalError",
    "OperationJournal",
    "OperationRecord",
    "OperationState",
    "PrivilegedDispatcher",
    "PrivilegedRequest",
    "RemoteOutcome",
    "RemoteTransport",
    "TargetBlockedError",
    "TransportLost",
    "bound_args",
    "new_operation_id",
]
