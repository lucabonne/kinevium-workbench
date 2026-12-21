"""Independent target classification and cryptographic approval binding.

Design references: §9.2–§9.3, D69.

Connection, environment, and execution context are tracked independently so
that all applicable restrictions apply simultaneously (for example, remote
hardware inside a container enforces remote, hardware, and container rules).
Any unknown or contradictory field permits inspection only.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

ConnectionKind = Literal["unknown", "local", "remote", "recorded"]
EnvironmentKind = Literal["unknown", "development", "simulation", "hardware", "recorded"]
ExecutionContextKind = Literal["unknown", "native", "container", "remote", "recorded"]

ApprovalStatus = Literal[
    "pending",
    "approved",
    "denied",
    "expired",
    "invalidated",
    "cancelled",
    "executed",
    "failed",
]

MAX_APPROVAL_TTL_SECONDS = 600

_INSPECT_ACTIONS: frozenset[str] = frozenset({"inspect", "inspect_graph", "read_metadata"})

_SENSITIVE_KEY_RE = re.compile(
    r"(?:password|passwd|secret|token|api[_-]?key|private[_-]?key|credential|"
    r"auth(?:orization)?|cookie|passphrase|bearer|cert(?:ificate)?)",
    re.IGNORECASE,
)

_SENSITIVE_VALUE_RE = re.compile(
    r"(?:-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----|Bearer\s+\S+|gh[pousr]_[A-Za-z0-9_]{12,}|"
    r"sk-[A-Za-z0-9_-]{12,}|AKIA[0-9A-Z]{16})",
    re.IGNORECASE,
)


class ApprovalError(PermissionError):
    """Raised when an approval cannot be issued, approved, or consumed."""


class TargetClassification(BaseModel):
    """Independent classification dimensions for a target (D69)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    connection: ConnectionKind
    environment: EnvironmentKind
    execution_context: ExecutionContextKind
    container_id: str | None = None
    container_image: str | None = None


class EffectivePolicy(BaseModel):
    """Combined restrictions derived from all target classification dimensions."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    inspect_only: bool
    requires_authenticated_agent: bool
    no_general_remote_shell: bool
    requires_per_operation_approval: bool
    stop_is_mutation: bool
    requires_explicit_container_identity: bool
    no_docker_socket_for_ai: bool
    read_only_source: bool
    requires_republish_approval: bool
    restrictions: tuple[str, ...]


def effective_policy(classification: TargetClassification) -> EffectivePolicy:
    """Compute the intersection of all restrictions across classification fields.

    Every applicable dimension contributes its restrictions. Any ``unknown`` or
    contradictory combination (such as ``recorded`` paired with ``hardware``)
    forces ``inspect_only=True`` while retaining all dimension restrictions.
    """
    restrictions: set[str] = set()
    has_unknown = (
        classification.connection == "unknown"
        or classification.environment == "unknown"
        or classification.execution_context == "unknown"
    )

    is_recorded = (
        classification.connection == "recorded"
        or classification.environment == "recorded"
        or classification.execution_context == "recorded"
    )
    has_non_recorded = (
        classification.connection not in {"recorded", "unknown"}
        or classification.environment not in {"recorded", "unknown"}
        or classification.execution_context not in {"recorded", "unknown"}
    )
    is_contradictory = is_recorded and has_non_recorded

    inspect_only = has_unknown or is_contradictory
    if has_unknown:
        restrictions.add("inspect_only")
        restrictions.add("unknown_classification")
    if is_contradictory:
        restrictions.add("inspect_only")
        restrictions.add("ambiguous_classification")

    requires_authenticated_agent = (
        classification.connection == "remote" or classification.execution_context == "remote"
    )
    no_general_remote_shell = requires_authenticated_agent
    if requires_authenticated_agent:
        restrictions.add("remote_authenticated_agent")
        restrictions.add("remote_no_shell")
        restrictions.add("remote_target_policy")

    is_hardware = classification.environment == "hardware"
    if is_hardware:
        restrictions.add("hardware_per_operation_approval")
        restrictions.add("hardware_stop_is_mutation")
        restrictions.add("hardware_no_auto_retry")

    is_container = classification.execution_context == "container"
    if is_container:
        restrictions.add("container_explicit_identity")
        restrictions.add("container_no_docker_socket_for_ai")
        restrictions.add("container_no_privileged")

    if is_recorded:
        restrictions.add("recorded_read_only")
        restrictions.add("recorded_republish_requires_approval")

    if classification.environment in {"development", "simulation"}:
        restrictions.add("scoped_target_policy")

    return EffectivePolicy(
        inspect_only=inspect_only,
        requires_authenticated_agent=requires_authenticated_agent,
        no_general_remote_shell=no_general_remote_shell,
        requires_per_operation_approval=is_hardware,
        stop_is_mutation=is_hardware,
        requires_explicit_container_identity=is_container,
        no_docker_socket_for_ai=is_container,
        read_only_source=is_recorded,
        requires_republish_approval=is_recorded,
        restrictions=tuple(sorted(restrictions)),
    )


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _canonical_json(value: Any) -> str:
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    )


def _redact_args(value: Any) -> Any:
    if isinstance(value, Mapping):
        redacted: dict[str, Any] = {}
        for raw_key, raw_val in value.items():
            key = str(raw_key)
            if _SENSITIVE_KEY_RE.search(key):
                redacted[key] = "[REDACTED]"
            else:
                redacted[key] = _redact_args(raw_val)
        return redacted
    if isinstance(value, list):
        return [_redact_args(item) for item in value]
    if isinstance(value, tuple):
        return [_redact_args(item) for item in value]
    if isinstance(value, str) and _SENSITIVE_VALUE_RE.search(value):
        return "[REDACTED]"
    return value


def compute_operation_hash(
    *,
    checkout_id: str,
    target_id: str,
    classification: TargetClassification,
    actor: str,
    action: str,
    revision: str,
    exact_args_canonical_json: str,
    nonce: str,
) -> str:
    """Compute canonical SHA-256 hash binding an approval to its exact execution context."""
    binding_payload = _canonical_json(
        [
            checkout_id,
            target_id,
            classification.connection,
            classification.environment,
            classification.execution_context,
            actor,
            action,
            revision,
            exact_args_canonical_json,
            nonce,
        ]
    )
    return hashlib.sha256(binding_payload.encode("utf-8")).hexdigest()


class ApprovalRequest(BaseModel):
    """Immutable snapshot of a single-use approval request (no secret values stored)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    approval_id: str
    checkout_id: str
    target_id: str
    classification: TargetClassification
    actor: str
    action: str
    revision: str
    args_sha256: str
    redacted_args: dict[str, Any]
    nonce: str
    operation_hash: str
    status: ApprovalStatus
    created_at: datetime
    expires_at: datetime
    approved_by: str | None = None
    approved_at: datetime | None = None
    consumed_at: datetime | None = None
    reason: str | None = None
    invalidation_reason: str | None = None


class ApprovalBroker:
    """Manages creation, approval, context-change invalidation, and single-use consumption."""

    def __init__(
        self,
        *,
        clock: Callable[[], datetime] | None = None,
        default_ttl_seconds: int = MAX_APPROVAL_TTL_SECONDS,
    ) -> None:
        if not (1 <= default_ttl_seconds <= MAX_APPROVAL_TTL_SECONDS):
            raise ValueError(
                f"default_ttl_seconds must be between 1 and {MAX_APPROVAL_TTL_SECONDS}"
            )
        self._clock = clock or _utc_now
        self._default_ttl_seconds = default_ttl_seconds
        self._approvals: dict[str, ApprovalRequest] = {}

    def _now(self) -> datetime:
        now = self._clock()
        if now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("clock must return a timezone-aware datetime")
        return now.astimezone(timezone.utc)

    def _expire_if_due(self, record: ApprovalRequest, now: datetime) -> ApprovalRequest:
        if record.status in {"pending", "approved"} and now >= record.expires_at:
            expired = record.model_copy(update={"status": "expired"})
            self._approvals[record.approval_id] = expired
            return expired
        return record

    def get(self, approval_id: str) -> ApprovalRequest | None:
        record = self._approvals.get(approval_id)
        if record is None:
            return None
        return self._expire_if_due(record, self._now())

    def request_approval(
        self,
        *,
        checkout_id: str,
        target_id: str,
        classification: TargetClassification,
        actor: str,
        action: str,
        revision: str,
        args: Mapping[str, Any],
        reason: str | None = None,
        ttl_seconds: int | None = None,
    ) -> ApprovalRequest:
        """Create a ``pending`` single-use approval bound to exact target and arguments."""
        if not checkout_id or not target_id or not actor or not action or not revision:
            raise ValueError("checkout_id, target_id, actor, action, and revision are required")

        policy = effective_policy(classification)
        if policy.inspect_only and action not in _INSPECT_ACTIONS:
            raise ApprovalError(
                "Target classification is unknown or ambiguous; inspection only is permitted"
            )

        ttl = self._default_ttl_seconds if ttl_seconds is None else ttl_seconds
        if not (1 <= ttl <= MAX_APPROVAL_TTL_SECONDS):
            raise ValueError(f"ttl_seconds must be between 1 and {MAX_APPROVAL_TTL_SECONDS}")

        exact_args_json = _canonical_json(args)
        args_sha256 = hashlib.sha256(exact_args_json.encode("utf-8")).hexdigest()
        redacted = _redact_args(dict(args))
        nonce = secrets.token_urlsafe(32)
        operation_hash = compute_operation_hash(
            checkout_id=checkout_id,
            target_id=target_id,
            classification=classification,
            actor=actor,
            action=action,
            revision=revision,
            exact_args_canonical_json=exact_args_json,
            nonce=nonce,
        )
        now = self._now()
        record = ApprovalRequest(
            approval_id=f"apr_{secrets.token_hex(16)}",
            checkout_id=checkout_id,
            target_id=target_id,
            classification=classification,
            actor=actor,
            action=action,
            revision=revision,
            args_sha256=args_sha256,
            redacted_args=redacted if isinstance(redacted, dict) else {},
            nonce=nonce,
            operation_hash=operation_hash,
            status="pending",
            created_at=now,
            expires_at=now + timedelta(seconds=ttl),
            reason=reason,
        )
        self._approvals[record.approval_id] = record
        return record

    def approve(
        self,
        approval_id: str,
        *,
        approver: str,
        actor_is_ai: bool = False,
    ) -> ApprovalRequest:
        """Record explicit human approval for a pending, unexpired request."""
        if actor_is_ai:
            raise ApprovalError("AI clients cannot approve requests")
        if not approver:
            raise ValueError("approver must be non-empty")

        record = self._approvals.get(approval_id)
        if record is None:
            raise ApprovalError(f"Unknown approval_id: {approval_id!r}")
        now = self._now()
        record = self._expire_if_due(record, now)
        if record.status != "pending":
            raise ApprovalError(f"Approval {approval_id!r} cannot be approved from {record.status}")

        approved = record.model_copy(
            update={"status": "approved", "approved_by": approver, "approved_at": now}
        )
        self._approvals[approval_id] = approved
        return approved

    def deny(
        self,
        approval_id: str,
        *,
        reason: str | None = None,
    ) -> ApprovalRequest:
        """Deny a pending approval request."""
        record = self._approvals.get(approval_id)
        if record is None:
            raise ApprovalError(f"Unknown approval_id: {approval_id!r}")
        record = self._expire_if_due(record, self._now())
        if record.status not in {"pending", "approved"}:
            raise ApprovalError(f"Approval {approval_id!r} cannot be denied from {record.status}")
        denied = record.model_copy(update={"status": "denied", "invalidation_reason": reason})
        self._approvals[approval_id] = denied
        return denied

    def cancel(
        self,
        approval_id: str,
        *,
        reason: str | None = None,
    ) -> ApprovalRequest:
        """Cancel a pending or approved request before execution."""
        record = self._approvals.get(approval_id)
        if record is None:
            raise ApprovalError(f"Unknown approval_id: {approval_id!r}")
        record = self._expire_if_due(record, self._now())
        if record.status not in {"pending", "approved"}:
            raise ApprovalError(
                f"Approval {approval_id!r} cannot be cancelled from {record.status}"
            )
        cancelled = record.model_copy(update={"status": "cancelled", "invalidation_reason": reason})
        self._approvals[approval_id] = cancelled
        return cancelled

    def invalidate_on_context_change(
        self,
        target_id: str,
        *,
        new_classification: TargetClassification | None = None,
        new_revision: str | None = None,
        reason: str = "target_context_changed",
    ) -> list[str]:
        """Invalidate pending/approved requests for ``target_id`` when context changes."""
        invalidated: list[str] = []
        for approval_id, record in list(self._approvals.items()):
            if record.target_id != target_id or record.status not in {"pending", "approved"}:
                continue
            changed = (
                (new_classification is None and new_revision is None)
                or (new_classification is not None and new_classification != record.classification)
                or (new_revision is not None and new_revision != record.revision)
            )
            if changed:
                self._approvals[approval_id] = record.model_copy(
                    update={"status": "invalidated", "invalidation_reason": reason}
                )
                invalidated.append(approval_id)
        return invalidated

    def invalidate_for_checkout(
        self,
        checkout_id: str,
        *,
        reason: str = "workspace_trust_revoked",
    ) -> list[str]:
        """Invalidate all pending/approved requests tied to ``checkout_id``."""
        invalidated: list[str] = []
        for approval_id, record in list(self._approvals.items()):
            if record.checkout_id == checkout_id and record.status in {"pending", "approved"}:
                self._approvals[approval_id] = record.model_copy(
                    update={"status": "invalidated", "invalidation_reason": reason}
                )
                invalidated.append(approval_id)
        return invalidated

    def consume_approval(
        self,
        approval_id: str,
        *,
        checkout_id: str,
        target_id: str,
        classification: TargetClassification,
        actor: str,
        action: str,
        revision: str,
        args: Mapping[str, Any],
        nonce: str | None = None,
    ) -> ApprovalRequest:
        """Revalidate and atomically consume a single-use approved request."""
        record = self._approvals.get(approval_id)
        if record is None:
            raise ApprovalError(f"Unknown approval_id: {approval_id!r}")

        now = self._now()
        record = self._expire_if_due(record, now)
        if record.status == "executed":
            raise ApprovalError(f"Approval {approval_id!r} has already been consumed")
        if record.status != "approved":
            raise ApprovalError(
                f"Approval {approval_id!r} is not consumable (status={record.status})"
            )

        policy = effective_policy(classification)
        if policy.inspect_only and action not in _INSPECT_ACTIONS:
            self._approvals[approval_id] = record.model_copy(
                update={
                    "status": "invalidated",
                    "invalidation_reason": "classification_became_ambiguous",
                }
            )
            raise ApprovalError("Target classification is unknown or ambiguous; inspection only")

        if classification != record.classification:
            self._approvals[approval_id] = record.model_copy(
                update={
                    "status": "invalidated",
                    "invalidation_reason": "classification_changed",
                }
            )
            raise ApprovalError("Target classification changed since approval was created")

        if revision != record.revision:
            self._approvals[approval_id] = record.model_copy(
                update={"status": "invalidated", "invalidation_reason": "revision_changed"}
            )
            raise ApprovalError("Revision changed since approval was created")

        if nonce is not None and not hmac.compare_digest(nonce, record.nonce):
            raise ApprovalError("Approval nonce mismatch")

        exact_args_json = _canonical_json(args)
        expected_hash = compute_operation_hash(
            checkout_id=checkout_id,
            target_id=target_id,
            classification=classification,
            actor=actor,
            action=action,
            revision=revision,
            exact_args_canonical_json=exact_args_json,
            nonce=record.nonce,
        )
        if not hmac.compare_digest(expected_hash, record.operation_hash):
            raise ApprovalError("Approval operation hash mismatch")

        executed = record.model_copy(update={"status": "executed", "consumed_at": now})
        self._approvals[approval_id] = executed
        return executed
