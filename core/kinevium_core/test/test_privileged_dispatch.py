"""T-056: loss of connectivity during a privileged action (design §9.3, §12 / D70).

The remote target is a test double with an actuation counter and no physical effect.
It deliberately does not de-duplicate operation IDs, so any re-send would be counted.
"""

from __future__ import annotations

import asyncio
import os
import stat
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, Literal

import pytest

from kinevium_core.operations import (
    DuplicateOperationError,
    JournalError,
    OperationJournal,
    PrivilegedDispatcher,
    PrivilegedRequest,
    RemoteOutcome,
    TargetBlockedError,
    TransportLost,
    bound_args,
    new_operation_id,
)
from kinevium_core.security.approvals import (
    ApprovalBroker,
    ApprovalError,
    ApprovalRequest,
    TargetClassification,
)

# "before_ack_executes" is the worst case of (b): the agent acts although the core saw nothing.
DropPoint = Literal["before_receipt", "before_ack", "before_ack_executes", "before_result"]
DROP_POINTS: tuple[DropPoint, ...] = (
    "before_receipt",
    "before_ack",
    "before_ack_executes",
    "before_result",
)
EXECUTED: dict[DropPoint, int] = {
    "before_receipt": 0,
    "before_ack": 0,
    "before_ack_executes": 1,
    "before_result": 1,
}

HARDWARE = TargetClassification(
    connection="remote", environment="hardware", execution_context="native"
)
SECRET_PARAM = "s3cr3t-param-value"  # noqa: S105


class FakeAgent:
    """Target side: survives reconnects; may lose its receipts across a restart."""

    def __init__(self, target_id: str = "target-a") -> None:
        self.target_id = target_id
        self.actuations = 0
        self.invocations = 0
        self.remembers = True
        self.done: set[str] = set()

    def actuate(self, operation_id: str) -> None:
        self.actuations += 1
        self.done.add(operation_id)

    def restart(self, *, remember: bool) -> None:
        self.remembers = remember
        if not remember:
            self.done.clear()


class FakeConnection:
    def __init__(
        self,
        agent: FakeAgent,
        connection_id: str,
        drop: DropPoint | None = None,
        on_receive: Callable[[], None] | None = None,
    ) -> None:
        self.agent = agent
        self.connection_id = connection_id
        self.target_id = agent.target_id
        self.drop = drop
        self.on_receive = on_receive
        self.down = False

    def _lose(self) -> None:
        self.down = True
        raise TransportLost("link dropped")

    async def invoke(
        self,
        operation_id: str,
        action: str,
        params: Mapping[str, Any],
        on_ack: Callable[[], None],
    ) -> Literal["succeeded", "failed"]:
        self.agent.invocations += 1
        if self.down or self.drop == "before_receipt":
            self._lose()
        if self.on_receive is not None:
            self.on_receive()
        if self.drop == "before_ack":
            self._lose()
        if self.drop == "before_ack_executes":
            self.agent.actuate(operation_id)
            self._lose()
        on_ack()
        self.agent.actuate(operation_id)
        if self.drop == "before_result":
            self._lose()
        return "succeeded"

    async def query(self, operation_id: str) -> RemoteOutcome:
        if self.down:
            raise TransportLost("link dropped")
        if not self.agent.remembers:
            return "unknown"
        return "succeeded" if operation_id in self.agent.done else "not_executed"


def _request(
    broker: ApprovalBroker,
    *,
    target_id: str = "target-a",
    connection_id: str = "conn-1",
    classification: TargetClassification = HARDWARE,
) -> ApprovalRequest:
    record = broker.request_approval(
        checkout_id="checkout-1",
        target_id=target_id,
        classification=classification,
        actor="operator",
        action="launch",
        revision="rev-1",
        args=bound_args(connection_id, {"note": SECRET_PARAM}),
    )
    return broker.approve(record.approval_id, approver="operator")


def _op(
    approval: ApprovalRequest,
    operation_id: str,
    *,
    target_id: str = "target-a",
    classification: TargetClassification = HARDWARE,
) -> PrivilegedRequest:
    return PrivilegedRequest(
        operation_id=operation_id,
        approval_id=approval.approval_id,
        checkout_id="checkout-1",
        target_id=target_id,
        classification=classification,
        actor="operator",
        action="launch",
        revision="rev-1",
        params={"note": SECRET_PARAM},
    )


def _rig(
    directory: Path, drop: DropPoint | None
) -> tuple[FakeAgent, ApprovalBroker, OperationJournal, PrivilegedDispatcher]:
    agent = FakeAgent()
    broker = ApprovalBroker()
    journal = OperationJournal(directory)
    dispatcher = PrivilegedDispatcher(
        journal=journal, approvals=broker, transport=FakeConnection(agent, "conn-1", drop)
    )
    return agent, broker, journal, dispatcher


def test_successful_operation_runs_once_and_cannot_be_repeated(tmp_path: Path) -> None:
    async def scenario() -> None:
        agent, broker, journal, dispatcher = _rig(tmp_path, None)
        approval = _request(broker)
        op = new_operation_id()
        assert (await dispatcher.dispatch(_op(approval, op))).state == "succeeded"
        with pytest.raises(DuplicateOperationError):
            await dispatcher.dispatch(_op(approval, op))
        with pytest.raises(ApprovalError, match="already been consumed"):
            await dispatcher.dispatch(_op(approval, new_operation_id()))
        assert agent.actuations == agent.invocations == 1
        journal.close()

    asyncio.run(scenario())


@pytest.mark.parametrize("remember", [True, False])
@pytest.mark.parametrize("drop", DROP_POINTS)
def test_t056_drop_is_unknown_until_reconciled_and_never_resent(
    tmp_path: Path, drop: DropPoint, remember: bool
) -> None:
    async def scenario() -> None:
        agent, broker, journal, dispatcher = _rig(tmp_path, drop)
        approval = _request(broker)
        op = new_operation_id()

        assert (await dispatcher.dispatch(_op(approval, op))).state == "unknown"
        assert agent.actuations == EXECUTED[drop] <= 1
        # The dead link cannot answer: still unknown.
        assert (await dispatcher.reconcile(op)).state == "unknown"

        agent.restart(remember=remember)
        dispatcher.attach(FakeConnection(agent, "conn-2"))
        record = journal.get(op)
        assert record is not None and record.state == "unknown"
        assert agent.invocations == 1, "reconnecting must not re-dispatch"

        [resolved] = await dispatcher.reconcile_unknown()
        if not remember:
            assert resolved.state == "unknown"
        elif EXECUTED[drop]:
            assert (resolved.state, resolved.reason) == ("succeeded", "reconciled")
        else:
            assert (resolved.state, resolved.reason) == ("failed", "not_executed")
        assert agent.invocations == 1
        assert agent.actuations == EXECUTED[drop]
        journal.close()

    asyncio.run(scenario())


@pytest.mark.parametrize("drop", DROP_POINTS)
def test_t056_retry_needs_resolution_new_id_and_new_approval(
    tmp_path: Path, drop: DropPoint
) -> None:
    async def scenario() -> None:
        agent, broker, journal, dispatcher = _rig(tmp_path, drop)
        used = _request(broker)
        spare = _request(broker)  # approved before the drop, never used
        op = new_operation_id()
        await dispatcher.dispatch(_op(used, op))
        agent.restart(remember=False)
        dispatcher.attach(FakeConnection(agent, "conn-2"))

        fresh = _request(broker, connection_id="conn-2")
        with pytest.raises(TargetBlockedError):
            await dispatcher.dispatch(_op(fresh, new_operation_id()))
        with pytest.raises(DuplicateOperationError):
            await dispatcher.dispatch(_op(fresh, op))
        with pytest.raises(PermissionError, match="AI clients"):
            dispatcher.verify_unknown(op, verified_by="assistant", actor_is_ai=True)
        verified = dispatcher.verify_unknown(op, verified_by="operator")
        assert (verified.state, verified.verified_by) == ("unknown", "operator")

        with pytest.raises(ApprovalError, match="already been consumed"):
            await dispatcher.dispatch(_op(used, new_operation_id()))
        with pytest.raises(ApprovalError, match="invalidated"):
            await dispatcher.dispatch(_op(spare, new_operation_id()))
        assert agent.invocations == 1

        retry = await dispatcher.dispatch(_op(fresh, new_operation_id()))
        assert retry.state == "succeeded"
        assert agent.actuations == EXECUTED[drop] + 1
        journal.close()

    asyncio.run(scenario())


def test_t056_changed_connection_environment_or_target_is_refused(tmp_path: Path) -> None:
    """Binding holds by itself (approvals made after the drop, so not merely invalidated)."""

    async def scenario() -> None:
        agent, broker, journal, dispatcher = _rig(tmp_path, "before_result")
        await dispatcher.dispatch(_op(_request(broker), new_operation_id()))
        dispatcher.attach(FakeConnection(agent, "conn-2"))
        await dispatcher.reconcile_unknown()

        stale_connection = _request(broker, connection_id="conn-1")
        with pytest.raises(ApprovalError, match="hash mismatch"):
            await dispatcher.dispatch(_op(stale_connection, new_operation_id()))

        simulation = HARDWARE.model_copy(update={"environment": "simulation"})
        approved = _request(broker, connection_id="conn-2")
        with pytest.raises(ApprovalError, match="classification changed"):
            await dispatcher.dispatch(_op(approved, new_operation_id(), classification=simulation))

        approved = _request(broker, connection_id="conn-2")
        with pytest.raises(PermissionError, match="not to the approved target"):
            await dispatcher.dispatch(_op(approved, new_operation_id(), target_id="target-b"))
        other = FakeAgent("target-b")
        dispatcher.attach(FakeConnection(other, "conn-2"))
        with pytest.raises(ApprovalError, match="hash mismatch"):
            await dispatcher.dispatch(_op(approved, new_operation_id(), target_id="target-b"))

        assert agent.invocations == 1 and other.invocations == 0
        journal.close()

    asyncio.run(scenario())


@pytest.mark.parametrize("drop", DROP_POINTS)
def test_t056_journal_survives_restart_and_holds_no_secrets(
    tmp_path: Path, drop: DropPoint
) -> None:
    async def scenario() -> None:
        agent, broker, journal, dispatcher = _rig(tmp_path, drop)
        approval = _request(broker)
        op = new_operation_id()
        await dispatcher.dispatch(_op(approval, op))
        journal.close()

        reopened = OperationJournal(tmp_path)
        record = reopened.get(op)
        assert record is not None and record.state == "unknown"
        assert agent.invocations == 1
        restarted = PrivilegedDispatcher(
            journal=reopened,
            approvals=ApprovalBroker(),
            transport=FakeConnection(agent, "conn-2"),
        )
        with pytest.raises(DuplicateOperationError):
            await restarted.dispatch(_op(approval, op))
        [resolved] = await restarted.reconcile_unknown()
        assert resolved.state == ("succeeded" if EXECUTED[drop] else "failed")
        assert agent.invocations == 1
        reopened.close()

        final = OperationJournal(tmp_path)
        assert final.get(op) == resolved
        text = final.path.read_text(encoding="utf-8")
        for secret in (
            approval.approval_id,
            approval.nonce,
            approval.operation_hash,
            SECRET_PARAM,
        ):
            assert secret not in text
        assert stat.S_IMODE(final.path.stat().st_mode) == 0o600
        final.close()

    asyncio.run(scenario())


def test_t056_dispatched_is_durable_before_send(tmp_path: Path) -> None:
    """A core that dies while sending finds the operation ``unknown``, not absent."""
    crashed = tmp_path / "crashed"
    live = tmp_path / "live"
    crashed.mkdir()
    live.mkdir()

    async def scenario() -> None:
        agent, broker, journal, dispatcher = _rig(live, None)
        dispatcher.attach(
            FakeConnection(
                agent,
                "conn-1",
                on_receive=lambda: (crashed / journal.path.name).write_bytes(
                    journal.path.read_bytes()
                ),
            )
        )
        op = new_operation_id()
        await dispatcher.dispatch(_op(_request(broker), op))
        journal.close()

        after_crash = OperationJournal(crashed)
        record = after_crash.get(op)
        assert record is not None
        assert (record.state, record.reason) == ("unknown", "process_restarted")
        after_crash.close()

    asyncio.run(scenario())


def test_journal_drops_torn_tail_but_refuses_corruption_and_second_writer(
    tmp_path: Path,
) -> None:
    journal = OperationJournal(tmp_path)
    journal.create("op-1", {"target_id": "target-a"})
    journal.transition("op-1", "dispatched")
    with pytest.raises(JournalError, match="another writer"):
        OperationJournal(tmp_path)
    with pytest.raises(JournalError, match="Illegal transition"):
        journal.transition("op-1", "requested")
    journal.close()

    with journal.path.open("ab") as handle:
        handle.write(b'{"operation_id":"op-1","sta')
    reopened = OperationJournal(tmp_path)
    record = reopened.get("op-1")
    assert record is not None and record.state == "unknown"
    reopened.close()

    with journal.path.open("ab") as handle:
        handle.write(b"not json\n")
    with pytest.raises(JournalError, match="corrupt"):
        OperationJournal(tmp_path)


def test_journal_entry_is_synced_before_it_counts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D70: the caller may only send after the record would survive a power loss."""
    journal = OperationJournal(tmp_path)
    synced: list[int] = []
    real_fsync = os.fsync

    def recording_fsync(fd: int) -> None:
        real_fsync(fd)
        synced.append(journal.path.stat().st_size)

    monkeypatch.setattr(os, "fsync", recording_fsync)
    try:
        operation_id = new_operation_id()
        journal.create(operation_id, {"target_id": "target-a"})
        assert synced == [journal.path.stat().st_size]

        def failing_fsync(_fd: int) -> None:
            raise OSError("disk error")

        monkeypatch.setattr(os, "fsync", failing_fsync)
        with pytest.raises(OSError, match="disk error"):
            journal.transition(operation_id, "dispatched")
        assert journal.get(operation_id).state == "requested"
        with pytest.raises(JournalError):
            journal.transition(operation_id, "dispatched")
    finally:
        monkeypatch.undo()
        journal.close()
