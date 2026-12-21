"""Default-deny user-controlled file access grant broker (including AI sandbox).

Design references: §5.1.2, D48, D54.

Key invariants:
- Default deny: no grant means no access.
- AI clients can never grant themselves access.
- A ``resource`` grant separates ``read`` and ``write`` scopes.
- A ``session_worktree`` grant (D54) allows read/write inside that session's own
  worktree root with one approval; exclusions still apply inside the worktree
  and everything outside it remains denied.
- Every access rechecks canonical path, symlink escape, hard-link risk, expiry,
  revocation, checkout binding, and exclusion policies.
"""

from __future__ import annotations

import os
import secrets
import stat
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from kinevium_core.security.exclusions import ExclusionPolicy, PolicyChannel, PolicyDecision

GrantScopeKind = Literal["resource", "session_worktree"]
GrantMode = Literal["read", "write"]


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _require_aware_utc(dt: datetime, field_name: str) -> datetime:
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError(f"{field_name} must be a timezone-aware datetime")
    return dt.astimezone(timezone.utc)


def _is_within(child: Path, root: Path) -> bool:
    try:
        child.relative_to(root)
    except ValueError:
        return False
    return True


def _canonicalize_root(root: Path) -> Path:
    raw = os.fspath(root)
    if "\x00" in raw:
        raise ValueError("Grant root path contains NUL byte")
    return Path(os.path.realpath(raw))


class FileGrant(BaseModel):
    """Immutable record of a user-approved file or session-worktree grant."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    grant_id: str
    checkout_id: str
    client_id: str
    scope_kind: GrantScopeKind
    allowed_roots: tuple[Path, ...]
    mode: GrantMode
    created_at: datetime
    expires_at: datetime
    revoked: bool = False
    purpose: str | None = None


class AccessDecision(BaseModel):
    """Result of a default-deny grant and exclusion policy check."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    allowed: bool
    reason: str
    grant_id: str | None = None
    policy_decision: PolicyDecision | None = None


class FileGrantBroker:
    """In-memory default-deny broker enforcing scoped file grants and exclusions."""

    def __init__(
        self,
        checkout_id: str,
        exclusion_policy: ExclusionPolicy,
        *,
        workspace_root: Path | None = None,
        clock: Callable[[], datetime] | None = None,
        reject_hardlinks: bool = True,
    ) -> None:
        if not checkout_id:
            raise ValueError("checkout_id must be non-empty")
        self._checkout_id = checkout_id
        self._exclusion_policy = exclusion_policy
        self._workspace_root = (
            _canonicalize_root(workspace_root) if workspace_root is not None else None
        )
        self._clock = clock or _utc_now
        self._reject_hardlinks = reject_hardlinks
        self._grants: dict[str, FileGrant] = {}
        self._change_callbacks: list[Callable[[], object]] = []

    @property
    def checkout_id(self) -> str:
        return self._checkout_id

    @property
    def exclusion_policy(self) -> ExclusionPolicy:
        return self._exclusion_policy

    def register_change_callback(self, callback: Callable[[], object]) -> None:
        """Register a callback invoked after access narrows (revocation or new policy)."""
        self._change_callbacks.append(callback)

    def _notify_changed(self) -> None:
        for callback in list(self._change_callbacks):
            callback()

    def set_exclusion_policy(self, exclusion_policy: ExclusionPolicy) -> None:
        """Replace the exclusion policy; later checks and subscribers see it at once."""
        self._exclusion_policy = exclusion_policy
        self._notify_changed()

    def grant(
        self,
        *,
        client_id: str,
        scope_kind: GrantScopeKind,
        allowed_roots: Sequence[Path],
        mode: GrantMode,
        expires_at: datetime | None = None,
        ttl_seconds: int = 3600,
        purpose: str | None = None,
        actor_is_ai: bool = False,
        checkout_id: str | None = None,
    ) -> FileGrant:
        """Issue an explicit human-approved file grant."""
        if actor_is_ai:
            raise PermissionError("AI clients cannot grant themselves file access")
        if not client_id:
            raise ValueError("client_id must be non-empty")
        if not allowed_roots:
            raise ValueError("allowed_roots must contain at least one path")

        bound_checkout = checkout_id if checkout_id is not None else self._checkout_id
        if bound_checkout != self._checkout_id:
            raise PermissionError(
                f"Cannot issue grant for mismatched checkout_id {bound_checkout!r}"
            )

        now = _require_aware_utc(self._clock(), "now")
        if expires_at is not None:
            resolved_expiry = _require_aware_utc(expires_at, "expires_at")
        else:
            if ttl_seconds <= 0:
                raise ValueError("ttl_seconds must be positive")
            resolved_expiry = now + timedelta(seconds=ttl_seconds)

        if resolved_expiry <= now:
            raise ValueError("expires_at must be in the future")

        canonical_roots = tuple(_canonicalize_root(p) for p in allowed_roots)
        grant_record = FileGrant(
            grant_id=f"grt_{secrets.token_hex(16)}",
            checkout_id=bound_checkout,
            client_id=client_id,
            scope_kind=scope_kind,
            allowed_roots=canonical_roots,
            mode=mode,
            created_at=now,
            expires_at=resolved_expiry,
            revoked=False,
            purpose=purpose,
        )
        self._grants[grant_record.grant_id] = grant_record
        return grant_record

    def grant_session_worktree(
        self,
        *,
        client_id: str,
        worktree_root: Path,
        expires_at: datetime | None = None,
        ttl_seconds: int = 3600,
        purpose: str | None = "session_worktree",
        actor_is_ai: bool = False,
        mode: GrantMode = "write",
    ) -> FileGrant:
        """Issue one-approval session-worktree grant scoped to ``worktree_root`` (D54).

        A ``write`` session-worktree grant authorizes both read and write inside
        ``worktree_root`` only; exclusion policies still apply and paths outside
        the worktree remain denied.
        """
        return self.grant(
            client_id=client_id,
            scope_kind="session_worktree",
            allowed_roots=(worktree_root,),
            mode=mode,
            expires_at=expires_at,
            ttl_seconds=ttl_seconds,
            purpose=purpose,
            actor_is_ai=actor_is_ai,
        )

    def get_grant(self, grant_id: str) -> FileGrant | None:
        return self._grants.get(grant_id)

    def list_grants(self, *, client_id: str | None = None) -> list[FileGrant]:
        grants = list(self._grants.values())
        if client_id is not None:
            grants = [g for g in grants if g.client_id == client_id]
        return grants

    def revoke_grant(self, grant_id: str) -> bool:
        """Immediately revoke ``grant_id``."""
        grant = self._grants.get(grant_id)
        if grant is None:
            return False
        if not grant.revoked:
            self._grants[grant_id] = grant.model_copy(update={"revoked": True})
            self._notify_changed()
        return True

    def revoke_for_checkout(self, checkout_id: str) -> int:
        """Immediately revoke all grants bound to ``checkout_id``."""
        revoked_count = 0
        for grant_id, grant in list(self._grants.items()):
            if grant.checkout_id == checkout_id and not grant.revoked:
                self._grants[grant_id] = grant.model_copy(update={"revoked": True})
                revoked_count += 1
        if revoked_count:
            self._notify_changed()
        return revoked_count

    def _mode_permitted(self, grant: FileGrant, requested_mode: GrantMode) -> bool:
        if grant.scope_kind == "session_worktree" and grant.mode == "write":
            return requested_mode in {"read", "write"}
        return grant.mode == requested_mode

    def _check_exclusion_for_grant(
        self,
        channel: PolicyChannel,
        grant: FileGrant,
        grant_root: Path,
        candidate_path: Path,
        real_target: Path,
    ) -> PolicyDecision:
        # Always enforce exclusion policy relative to the grant root (using parent
        # if the grant root itself is a regular file) so exclusions apply inside
        # session worktrees even when outside workspace_root.
        base_root = (
            grant_root
            if grant.scope_kind == "session_worktree" or grant_root.is_dir()
            else grant_root.parent
        )
        decision = self._exclusion_policy.check_path(channel, base_root, real_target)
        if not decision.allowed:
            return decision

        # Also check the unresolved candidate path when it sits inside base_root.
        link_decision = self._exclusion_policy.check_path(channel, base_root, candidate_path)
        if not link_decision.allowed and link_decision.reason != "path_outside_root":
            return link_decision

        # If workspace_root is configured and target lies inside it, enforce rules
        # relative to workspace_root too (e.g. ".kinevium/local/**" on a file grant).
        if self._workspace_root is not None and _is_within(real_target, self._workspace_root):
            ws_decision = self._exclusion_policy.check_path(
                channel, self._workspace_root, real_target
            )
            if not ws_decision.allowed:
                return ws_decision

        return decision

    def _is_hardlink_blocked(self, real_target: Path) -> bool:
        if not self._reject_hardlinks:
            return False
        try:
            st = os.lstat(real_target)
        except OSError:
            return False
        return stat.S_ISREG(st.st_mode) and st.st_nlink > 1

    def check_access(
        self,
        client_id: str,
        target_path: Path | str,
        requested_mode: GrantMode,
        *,
        channel: PolicyChannel = "ai_access",
        checkout_id: str | None = None,
    ) -> AccessDecision:
        """Recheck grant, canonical path, symlinks, hardlinks, expiry, and exclusions."""
        bound_checkout = checkout_id if checkout_id is not None else self._checkout_id
        if bound_checkout != self._checkout_id:
            return AccessDecision(allowed=False, reason="checkout_mismatch")

        raw = os.fspath(target_path)
        if "\x00" in raw:
            return AccessDecision(allowed=False, reason="invalid_path")

        candidate = Path(raw)
        real_target = Path(os.path.realpath(raw))
        now = _require_aware_utc(self._clock(), "now")

        if self._is_hardlink_blocked(real_target):
            return AccessDecision(allowed=False, reason="hardlink_not_permitted")

        saw_revoked = False
        saw_expired = False
        last_exclusion: PolicyDecision | None = None

        for grant in self._grants.values():
            if grant.client_id != client_id or grant.checkout_id != bound_checkout:
                continue
            if not self._mode_permitted(grant, requested_mode):
                continue

            matched_root: Path | None = None
            for root in grant.allowed_roots:
                if _is_within(real_target, root):
                    matched_root = root
                    break
            if matched_root is None:
                continue

            if grant.revoked:
                saw_revoked = True
                continue
            if now >= grant.expires_at:
                saw_expired = True
                continue

            policy_decision = self._check_exclusion_for_grant(
                channel, grant, matched_root, candidate, real_target
            )
            if not policy_decision.allowed:
                last_exclusion = policy_decision
                continue

            return AccessDecision(
                allowed=True,
                reason="allowed",
                grant_id=grant.grant_id,
                policy_decision=policy_decision,
            )

        if last_exclusion is not None:
            return AccessDecision(
                allowed=False,
                reason=f"excluded:{last_exclusion.reason}",
                policy_decision=last_exclusion,
            )
        if saw_revoked:
            return AccessDecision(allowed=False, reason="grant_revoked")
        if saw_expired:
            return AccessDecision(allowed=False, reason="grant_expired")
        return AccessDecision(allowed=False, reason="no_matching_grant")

    def check_derived_access(
        self,
        client_id: str,
        subject: str,
        *,
        channel: PolicyChannel = "ai_access",
        source_paths: Sequence[Path | str] = (),
        source_topics: Sequence[str] = (),
        source_parameters: Sequence[str] = (),
        source_log_streams: Sequence[str] = (),
        requested_mode: GrantMode = "read",
        checkout_id: str | None = None,
    ) -> AccessDecision:
        """Check access to derived metadata by validating exclusions and all source grants."""
        bound_checkout = checkout_id if checkout_id is not None else self._checkout_id
        if bound_checkout != self._checkout_id:
            return AccessDecision(allowed=False, reason="checkout_mismatch")

        # Require an active grant for every referenced source path.
        for source_path in source_paths:
            path_access = self.check_access(
                client_id,
                source_path,
                requested_mode,
                channel=channel,
                checkout_id=bound_checkout,
            )
            if not path_access.allowed:
                return AccessDecision(
                    allowed=False,
                    reason=f"derived_source_denied:{path_access.reason}",
                    policy_decision=path_access.policy_decision,
                )

        policy_decision = self._exclusion_policy.check_derived(
            channel,
            subject,
            workspace_root=self._workspace_root,
            source_paths=source_paths,
            source_topics=source_topics,
            source_parameters=source_parameters,
            source_log_streams=source_log_streams,
        )
        if not policy_decision.allowed:
            return AccessDecision(
                allowed=False,
                reason=f"excluded:{policy_decision.reason}",
                policy_decision=policy_decision,
            )

        return AccessDecision(
            allowed=True,
            reason="allowed",
            policy_decision=policy_decision,
        )
