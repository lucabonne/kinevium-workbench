"""App <-> core protocol v1.0 message models and D70 StreamTracker (design §12)."""

from __future__ import annotations

from typing import Annotated, Any, Final, Literal

from pydantic import BaseModel, Field, ValidationError

from kinevium_core.model.schema import (
    MODEL_SCHEMA_VERSION,
    Association,
    Change,
    Dependency,
    DomainContext,
    Endpoint,
    ExecutionEnvironment,
    InterfaceVariant,
    Issue,
    ModelCollection,
    Repository,
    Revision,
    RuntimeInstance,
    SourceImplementation,
    SystemModel,
    Target,
    Topic,
    Workspace,
)

PROTOCOL_VERSION: Final[str] = "1.0"

CompatMode = Literal["full", "read_only"]

#: Commands refused by the core (and disabled by the app) in ``read_only`` compat mode.
#: Anything not listed here belongs to the read-only compatible subset: ``auth``, ``ping``,
#: ``request_snapshot`` and ``select_scope`` plus all core -> app messages (hello, snapshot,
#: delta, ack, error). New mutating commands MUST be added to this set (design §12, D46, D70).
MUTATING_COMMANDS: Final[frozenset[str]] = frozenset({"request_ai_task"})


def negotiate_compat_mode(core_version: str, peer_version: str | None) -> CompatMode | None:
    """Negotiate the connection mode between two ``MAJOR.MINOR`` protocol versions.

    - Same major and same minor: ``"full"``.
    - Same major, different minor (or peer version unknown): ``"read_only"``, i.e. the
      documented compatible subset in which mutating commands are disabled.
    - Different major, or a malformed version: ``None`` (the connection must be refused).
    """
    if peer_version is None:
        return "read_only"
    core_parts = core_version.split(".")
    peer_parts = peer_version.split(".")
    if len(peer_parts) < 2 or not all(p.isdigit() for p in peer_parts):
        return None
    if peer_parts[0] != core_parts[0]:
        return None
    return "full" if peer_parts[1] == core_parts[1] else "read_only"


DeltaOpKind = Literal["set", "remove"]
DeltaApplyResult = Literal[
    "applied",
    "ignored_old_stream",
    "ignored_duplicate",
    "ignored_stale",
    "resync_required",
]

_COLLECTION_MODELS: Final[dict[str, type[BaseModel]]] = {
    "workspaces": Workspace,
    "repositories": Repository,
    "revisions": Revision,
    "targets": Target,
    "environments": ExecutionEnvironment,
    "contexts": DomainContext,
    "sources": SourceImplementation,
    "runtime": RuntimeInstance,
    "associations": Association,
    "interfaces": InterfaceVariant,
    "endpoints": Endpoint,
    "topics": Topic,
    "dependencies": Dependency,
    "changes": Change,
    "issues": Issue,
}


# ---------------------------------------------------------------------------
# Core -> App messages
# ---------------------------------------------------------------------------


class HelloMessage(BaseModel):
    """Initial capability and version negotiation banner from core to app."""

    msg_type: Literal["hello"] = "hello"
    protocol_version: str = PROTOCOL_VERSION
    supported_capabilities: list[str] = Field(default_factory=list)
    schema_version: int = MODEL_SCHEMA_VERSION
    workspace_ids: list[str] = Field(default_factory=list)
    contexts: list[str] = Field(default_factory=list)
    mode: str = "offline"
    permissions: list[str] = Field(default_factory=list)
    compat_mode: CompatMode = "full"


class SnapshotMessage(BaseModel):
    """Full authoritative model snapshot starting a fresh stream_id (D70)."""

    msg_type: Literal["snapshot"] = "snapshot"
    stream_id: str
    seq: int
    model: SystemModel


class DeltaOp(BaseModel):
    """Single collection mutation inside a DeltaMessage."""

    op: DeltaOpKind
    collection: ModelCollection
    key: str
    value: dict[str, Any] | None = None


class DeltaMessage(BaseModel):
    """Sequenced atomic delta update belonging to an active stream_id (D70)."""

    msg_type: Literal["delta"] = "delta"
    stream_id: str
    seq: int
    prev_seq: int
    t: float
    ops: list[DeltaOp] = Field(default_factory=list)


class AckMessage(BaseModel):
    """Command acknowledgment carrying durable operation status."""

    msg_type: Literal["ack"] = "ack"
    cmd_id: str
    operation_id: str | None = None
    status: str
    reason: str | None = None


class ErrorMessage(BaseModel):
    """Structured protocol or command error from core to app."""

    msg_type: Literal["error"] = "error"
    code: str
    message: str
    cmd_id: str | None = None
    recoverable: bool = True


CoreToAppMessage = Annotated[
    HelloMessage | SnapshotMessage | DeltaMessage | AckMessage | ErrorMessage,
    Field(discriminator="msg_type"),
]


# ---------------------------------------------------------------------------
# App -> Core messages
# ---------------------------------------------------------------------------


class AuthMessage(BaseModel):
    """Authentication handshake message sent before exposing workspace data."""

    msg_type: Literal["auth"] = "auth"
    token: str
    client_protocol_version: str | None = None


class RequestSnapshotMessage(BaseModel):
    """Request a fresh snapshot for the specified scope."""

    msg_type: Literal["request_snapshot"] = "request_snapshot"
    cmd_id: str
    workspace_ids: list[str] = Field(default_factory=list)
    revision_ids: list[str] = Field(default_factory=list)
    target_ids: list[str] = Field(default_factory=list)
    contexts: list[str] = Field(default_factory=list)


class SelectScopeMessage(BaseModel):
    """Update the client's active scope subscription (starts a fresh stream_id)."""

    msg_type: Literal["select_scope"] = "select_scope"
    cmd_id: str
    workspace_ids: list[str] = Field(default_factory=list)
    revision_ids: list[str] = Field(default_factory=list)
    target_ids: list[str] = Field(default_factory=list)
    contexts: list[str] = Field(default_factory=list)


class PingMessage(BaseModel):
    """Liveness heartbeat from app to core."""

    msg_type: Literal["ping"] = "ping"
    cmd_id: str
    t: float


class RequestAiTaskMessage(BaseModel):
    """Request an optional AI task using request_kind to avoid nested type collisions."""

    msg_type: Literal["request_ai_task"] = "request_ai_task"
    cmd_id: str
    request_kind: str
    source_id: str
    revision_id: str | None = None


AppToCoreMessage = Annotated[
    AuthMessage | RequestSnapshotMessage | SelectScopeMessage | PingMessage | RequestAiTaskMessage,
    Field(discriminator="msg_type"),
]


# ---------------------------------------------------------------------------
# D70 Stream state tracker
# ---------------------------------------------------------------------------


class StreamTracker:
    """Applies snapshots and sequenced deltas atomically per design §12 / D70.

    - A valid ``SnapshotMessage`` establishes a fresh ``stream_id`` with
      ``seq == model.sequence`` and clears ``stale`` / ``needs_resync``.
    - A ``DeltaMessage`` is applied atomically only when ``stream_id`` matches,
      ``prev_seq == last_seq``, and ``seq == prev_seq + 1``.
    - Duplicate deltas (``seq <= last_seq``) and deltas from other/old streams
      are ignored without mutating state or marking the live stream stale.
    - Sequence gaps or invalid patches freeze the current model as ``stale`` and
      set ``needs_resync = True`` without committing partial mutations.
    """

    def __init__(self) -> None:
        self.stream_id: str | None = None
        self.last_seq: int | None = None
        self.model: SystemModel | None = None
        self.stale: bool = False
        self.needs_resync: bool = True
        self.last_error: str | None = None
        self._old_streams: set[str] = set()

    def apply_snapshot(self, msg: SnapshotMessage) -> None:
        """Accept a fresh validated snapshot, replacing any stale state."""
        if not msg.stream_id:
            raise ValueError("Snapshot stream_id must be non-empty")
        if msg.stream_id == self.stream_id or msg.stream_id in self._old_streams:
            raise ValueError(f"Snapshot stream_id {msg.stream_id!r} must be fresh (D70)")
        if msg.seq != msg.model.sequence:
            raise ValueError(
                f"Snapshot seq {msg.seq} does not match model.sequence {msg.model.sequence}"
            )
        ref_errors = msg.model.validate_references()
        if ref_errors:
            raise ValueError("Snapshot failed reference validation: " + "; ".join(ref_errors))

        if self.stream_id is not None:
            self._old_streams.add(self.stream_id)

        self.stream_id = msg.stream_id
        self.last_seq = msg.seq
        self.model = msg.model.model_copy(deep=True)
        self.stale = False
        self.needs_resync = False
        self.last_error = None

    def mark_disconnected(self, reason: str = "disconnected") -> None:
        """Freeze the last known view as stale and request resynchronisation."""
        if self.model is not None:
            self.stale = True
        self.needs_resync = True
        self.last_error = reason

    def _freeze(self, reason: str) -> DeltaApplyResult:
        self.stale = True
        self.needs_resync = True
        self.last_error = reason
        return "resync_required"

    def apply_delta(self, msg: DeltaMessage) -> DeltaApplyResult:
        """Apply a delta message atomically according to D70 ordering rules."""
        if self.stream_id is None or self.last_seq is None or self.model is None:
            self.needs_resync = True
            self.last_error = "no snapshot received before delta"
            return "resync_required"

        if msg.stream_id != self.stream_id:
            return "ignored_old_stream"

        if self.stale:
            return "ignored_stale"

        if msg.seq <= self.last_seq:
            return "ignored_duplicate"

        if msg.prev_seq != self.last_seq or msg.seq != msg.prev_seq + 1:
            return self._freeze(
                f"sequence gap: expected prev_seq={self.last_seq}, seq={self.last_seq + 1}, "
                f"got prev_seq={msg.prev_seq}, seq={msg.seq}"
            )

        candidate = self.model.model_copy(deep=True)
        for idx, op in enumerate(msg.ops):
            model_cls = _COLLECTION_MODELS.get(op.collection)
            if model_cls is None:
                return self._freeze(f"op[{idx}]: unknown collection {op.collection!r}")
            collection_map: dict[str, Any] = getattr(candidate, op.collection)
            if op.op == "set":
                if op.value is None:
                    return self._freeze(f"op[{idx}]: set requires non-null value")
                try:
                    entity = model_cls.model_validate(op.value)
                except ValidationError as exc:
                    return self._freeze(f"op[{idx}]: invalid {op.collection} entity: {exc}")
                entity_id = getattr(entity, "id", None)
                if entity_id != op.key:
                    return self._freeze(
                        f"op[{idx}]: entity id {entity_id!r} does not match op key {op.key!r}"
                    )
                collection_map[op.key] = entity
            else:
                if op.value is not None:
                    return self._freeze(f"op[{idx}]: remove must not carry a value")
                collection_map.pop(op.key, None)

        candidate.sequence = msg.seq
        candidate.t = msg.t
        ref_errors = candidate.validate_references()
        if ref_errors:
            return self._freeze("delta failed reference validation: " + "; ".join(ref_errors))

        self.model = candidate
        self.last_seq = msg.seq
        self.last_error = None
        return "applied"


__all__ = [
    "MODEL_SCHEMA_VERSION",
    "MUTATING_COMMANDS",
    "PROTOCOL_VERSION",
    "CompatMode",
    "negotiate_compat_mode",
    "AckMessage",
    "AppToCoreMessage",
    "AuthMessage",
    "CoreToAppMessage",
    "DeltaApplyResult",
    "DeltaMessage",
    "DeltaOp",
    "DeltaOpKind",
    "ErrorMessage",
    "HelloMessage",
    "PingMessage",
    "RequestAiTaskMessage",
    "RequestSnapshotMessage",
    "SelectScopeMessage",
    "SnapshotMessage",
    "StreamTracker",
]
