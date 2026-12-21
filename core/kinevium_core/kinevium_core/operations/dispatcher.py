"""Privileged dispatch with approval binding and reconciliation (Phase 0 prototype).

Design §9.3, §12 (D70), threat model T-056. The transport is an interface only:
Phase 0 has no real remote agent, so it is exercised against a test double.

Rules enforced here:

* an operation consumes a single-use approval bound to actor, target,
  classification (environment), revision, parameters and connection ID;
* ``dispatched`` is durable before anything is sent;
* a lost link leaves the operation ``unknown``; nothing is ever re-sent;
* reconciliation only *queries* by operation ID;
* trying again is a new operation ID with a new approval, and is refused while
  an earlier operation on the same target is still unresolved.
"""

from __future__ import annotations

import secrets
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from kinevium_core.operations.journal import (
    DuplicateOperationError,
    OperationJournal,
    OperationRecord,
)
from kinevium_core.security.approvals import ApprovalBroker, TargetClassification

#: ``not_executed`` promises the peer has not run the ID and never will. A peer that cannot
#: promise that (for example it restarted without its receipts) must answer ``unknown``.
RemoteOutcome = Literal["succeeded", "failed", "not_executed", "unknown"]


class TransportLost(ConnectionError):
    """The link dropped; whether the peer acted is not known."""


class TargetBlockedError(PermissionError):
    """An earlier operation on this target has an unresolved outcome."""


class RemoteTransport(Protocol):
    """One authenticated connection to one target agent."""

    @property
    def connection_id(self) -> str: ...

    @property
    def target_id(self) -> str: ...

    async def invoke(
        self,
        operation_id: str,
        action: str,
        params: Mapping[str, Any],
        on_ack: Callable[[], None],
    ) -> Literal["succeeded", "failed"]: ...

    async def query(self, operation_id: str) -> RemoteOutcome: ...


@dataclass(frozen=True)
class PrivilegedRequest:
    """What the caller wants done, including the *currently observed* target context."""

    operation_id: str
    approval_id: str
    checkout_id: str
    target_id: str
    classification: TargetClassification
    actor: str
    action: str
    revision: str
    params: Mapping[str, Any]


def new_operation_id() -> str:
    return f"op_{secrets.token_hex(16)}"


def bound_args(connection_id: str, params: Mapping[str, Any]) -> dict[str, Any]:
    """Arguments an approval must be requested with, binding it to one connection."""
    return {"connection_id": connection_id, "params": dict(params)}


class PrivilegedDispatcher:
    """Sends each approved operation at most once."""

    def __init__(
        self,
        *,
        journal: OperationJournal,
        approvals: ApprovalBroker,
        transport: RemoteTransport,
    ) -> None:
        self._journal = journal
        self._approvals = approvals
        self._transport = transport

    def attach(self, transport: RemoteTransport) -> None:
        """Use a new connection after a reconnect. Sends nothing."""
        self._transport = transport

    async def dispatch(self, request: PrivilegedRequest) -> OperationRecord:
        """Consume the approval, journal, then send exactly once."""
        operation_id = request.operation_id
        transport = self._transport
        if self._journal.get(operation_id) is not None:
            raise DuplicateOperationError(f"Operation {operation_id!r} is already journalled")
        if request.target_id != transport.target_id:
            raise PermissionError("Connection is not to the approved target")
        if any(
            r.blocking and r.binding.get("target_id") == request.target_id
            for r in self._journal.records()
        ):
            raise TargetBlockedError("Reconcile or verify the unresolved operation first")

        approval = self._approvals.consume_approval(
            request.approval_id,
            checkout_id=request.checkout_id,
            target_id=request.target_id,
            classification=request.classification,
            actor=request.actor,
            action=request.action,
            revision=request.revision,
            args=bound_args(transport.connection_id, request.params),
        )
        # No await up to and including "dispatched", so the checks above cannot be raced.
        self._journal.create(
            operation_id,
            {
                "target_id": request.target_id,
                "checkout_id": request.checkout_id,
                "actor": request.actor,
                "action": request.action,
                "revision": request.revision,
                "connection_id": transport.connection_id,
                "connection": request.classification.connection,
                "environment": request.classification.environment,
                "execution_context": request.classification.execution_context,
                "args_sha256": approval.args_sha256,
            },
        )
        self._journal.transition(operation_id, "dispatched")

        def on_ack() -> None:
            self._journal.transition(operation_id, "acknowledged")

        try:
            outcome = await transport.invoke(operation_id, request.action, request.params, on_ack)
        except TransportLost:
            # Design §9.3: unused approvals for this target do not survive a disconnect.
            self._approvals.invalidate_on_context_change(request.target_id, reason="disconnected")
            return self._journal.transition(operation_id, "unknown", reason="transport_lost")
        except BaseException:
            self._journal.transition(operation_id, "unknown", reason="dispatch_interrupted")
            raise
        if outcome not in ("succeeded", "failed"):
            return self._journal.transition(operation_id, "unknown", reason="invalid_result")
        return self._journal.transition(operation_id, outcome)

    async def reconcile(self, operation_id: str) -> OperationRecord:
        """Ask the peer what happened to an ``unknown`` operation; never re-send it."""
        record = self._journal.get(operation_id)
        if record is None:
            raise KeyError(operation_id)
        transport = self._transport
        if record.state != "unknown" or record.binding.get("target_id") != transport.target_id:
            return record
        try:
            outcome = await transport.query(operation_id)
        except TransportLost:
            return record
        # Another reconcile may have resolved it while we awaited.
        current = self._journal.get(operation_id)
        assert current is not None  # noqa: S101 - journal entries are never removed
        if current.state != "unknown":
            return current
        if outcome == "succeeded":
            return self._journal.transition(operation_id, "succeeded", reason="reconciled")
        if outcome in ("failed", "not_executed"):
            reason = "reconciled" if outcome == "failed" else "not_executed"
            return self._journal.transition(operation_id, "failed", reason=reason)
        return current

    async def reconcile_unknown(self) -> list[OperationRecord]:
        """Reconcile every unknown operation for the connected target (call on reconnect)."""
        return [
            await self.reconcile(record.operation_id)
            for record in self._journal.records()
            if record.state == "unknown"
            and record.binding.get("target_id") == self._transport.target_id
        ]

    def verify_unknown(
        self, operation_id: str, *, verified_by: str, actor_is_ai: bool = False
    ) -> OperationRecord:
        """Unblock a target after a human checked it; the outcome is still ``unknown``."""
        if actor_is_ai:
            raise PermissionError("AI clients cannot verify target state")
        return self._journal.record_verification(operation_id, verified_by)
