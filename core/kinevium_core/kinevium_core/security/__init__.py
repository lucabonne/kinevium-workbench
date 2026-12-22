"""Security policy primitives for KINEVIUM core.

Implements local workspace identity and trust states (D47, D67), independent
per-channel exclusion policies (D44), default-deny file access grants (D48, D54),
target-classification and single-use approval binding (D69), and interprocess
workspace writer locking (D42, D67).
"""

from __future__ import annotations

from kinevium_core.security.approvals import (
    MAX_APPROVAL_TTL_SECONDS,
    ApprovalBroker,
    ApprovalError,
    ApprovalRequest,
    ApprovalStatus,
    ConnectionKind,
    EffectivePolicy,
    EnvironmentKind,
    ExecutionContextKind,
    TargetClassification,
    compute_operation_hash,
    effective_policy,
)
from kinevium_core.security.derived import (
    DerivedAccessError,
    DerivedChannel,
    DerivedStore,
)
from kinevium_core.security.exclusions import (
    ALL_CHANNELS,
    DEFAULT_DENY_PATH_GLOBS,
    ChannelRules,
    ExclusionPolicy,
    PolicyChannel,
    PolicyDecision,
    SubjectKind,
)
from kinevium_core.security.grants import (
    AccessDecision,
    FileGrant,
    FileGrantBroker,
    GrantMode,
    GrantScopeKind,
)
from kinevium_core.security.locks import (
    LockMetadata,
    StaleLockError,
    StaleLockReport,
    WorkspaceBusyError,
    WorkspaceWriterLock,
    inspect_stale_lock,
    resolve_canonical_lock_key,
)
from kinevium_core.security.trust import (
    TRUSTED_ALLOWED_OPERATIONS,
    TRUSTED_WITH_INTEGRATIONS_ALLOWED_OPERATIONS,
    UNTRUSTED_ALLOWED_OPERATIONS,
    VALID_TRUST_STATES,
    LocalTrustStore,
    TrustRecord,
    TrustState,
    TrustViolationError,
    assert_operation_allowed,
    derive_checkout_id,
)
from kinevium_core.security.workspace import WorkspaceAccessError, WorkspaceSecurity

__all__ = [
    "ALL_CHANNELS",
    "DEFAULT_DENY_PATH_GLOBS",
    "MAX_APPROVAL_TTL_SECONDS",
    "TRUSTED_ALLOWED_OPERATIONS",
    "TRUSTED_WITH_INTEGRATIONS_ALLOWED_OPERATIONS",
    "UNTRUSTED_ALLOWED_OPERATIONS",
    "VALID_TRUST_STATES",
    "AccessDecision",
    "ApprovalBroker",
    "ApprovalError",
    "ApprovalRequest",
    "ApprovalStatus",
    "ChannelRules",
    "ConnectionKind",
    "DerivedAccessError",
    "DerivedChannel",
    "DerivedStore",
    "EffectivePolicy",
    "EnvironmentKind",
    "ExclusionPolicy",
    "ExecutionContextKind",
    "FileGrant",
    "FileGrantBroker",
    "GrantMode",
    "GrantScopeKind",
    "LocalTrustStore",
    "LockMetadata",
    "PolicyChannel",
    "PolicyDecision",
    "StaleLockError",
    "StaleLockReport",
    "SubjectKind",
    "TargetClassification",
    "TrustRecord",
    "TrustState",
    "TrustViolationError",
    "WorkspaceAccessError",
    "WorkspaceBusyError",
    "WorkspaceSecurity",
    "WorkspaceWriterLock",
    "assert_operation_allowed",
    "compute_operation_hash",
    "derive_checkout_id",
    "effective_policy",
    "inspect_stale_lock",
    "resolve_canonical_lock_key",
]
