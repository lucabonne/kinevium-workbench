"""Composition point wiring trust, grants, approvals, hardened Git and the sandbox.

Design references: §5.1.1, §5.1.2, §5.4, D47, D48, D67, D69.

:class:`WorkspaceSecurity` is the single production entry point through which
callers open a :class:`~kinevium_core.git_safe.HardenedGitReader` or run a
launch evaluation under ``bwrap``. It

- re-reads the local trust state on every call (never acts on a stale decision),
- gates Git reads on ``hardened_git_read`` and launch evaluation on ``launch_eval``,
- requires a human-approved, single-use approval *and* a matching file grant for every
  path handed to the sandbox, and
- registers itself on :meth:`LocalTrustStore.register_revocation_callback` so that
  revoking trust revokes file grants and invalidates pending/approved approvals.
"""

from __future__ import annotations

import dataclasses
import os
from collections.abc import Sequence
from pathlib import Path

from kinevium_core.git_safe import HardenedGitReader
from kinevium_core.sandbox import SandboxPolicy, SandboxResult, run_sandboxed
from kinevium_core.security.approvals import ApprovalBroker, TargetClassification
from kinevium_core.security.exclusions import PolicyChannel
from kinevium_core.security.grants import FileGrantBroker
from kinevium_core.security.trust import (
    LocalTrustStore,
    TrustState,
    assert_operation_allowed,
)

LAUNCH_EVAL_ACTION = "launch_eval"


class WorkspaceAccessError(PermissionError):
    """Raised when a file grant does not cover a path requested for the sandbox."""


class WorkspaceSecurity:
    """Trust-gated access to hardened Git reads and sandboxed launch evaluation."""

    def __init__(
        self,
        workspace_root: Path,
        trust_store: LocalTrustStore,
        grants: FileGrantBroker,
        approvals: ApprovalBroker,
        *,
        git_exclusion_channel: PolicyChannel = "indexing",
    ) -> None:
        checkout_id, _state = trust_store.get_workspace_trust(workspace_root)
        if grants.checkout_id != checkout_id:
            raise ValueError("FileGrantBroker is bound to a different checkout than workspace_root")
        self._workspace_root = workspace_root.resolve()
        self._trust_store = trust_store
        self._grants = grants
        self._approvals = approvals
        self._checkout_id = checkout_id
        self._git_channel: PolicyChannel = git_exclusion_channel
        trust_store.register_revocation_callback(self._on_trust_revoked)

    @property
    def checkout_id(self) -> str:
        return self._checkout_id

    @property
    def trust_state(self) -> TrustState:
        """Current local trust state, read fresh from the store."""
        return self._trust_store.get_state(self._checkout_id)

    def _on_trust_revoked(self, checkout_id: str) -> None:
        """Cancel grants and approvals when trust is revoked or downgraded (D47, D67)."""
        self._grants.revoke_for_checkout(checkout_id)
        self._approvals.invalidate_for_checkout(checkout_id)

    def open_git_reader(self, *, timeout_seconds: float = 30.0) -> HardenedGitReader:
        """Open the hardened Git reader after the trust gate for ``hardened_git_read``."""
        assert_operation_allowed(self.trust_state, "hardened_git_read")
        policy = self._grants.exclusion_policy
        root = self._workspace_root

        def is_excluded(raw_path: str) -> bool:
            return not policy.check_repository_path(self._git_channel, root, raw_path).allowed

        return HardenedGitReader(root, is_excluded, timeout_seconds=timeout_seconds)

    def run_launch_eval(
        self,
        *,
        client_id: str,
        approval_id: str,
        target_id: str,
        classification: TargetClassification,
        actor: str,
        revision: str,
        command: Sequence[str],
        granted_paths: Sequence[Path],
        policy_template: SandboxPolicy | None = None,
        bwrap_bin: str | None = None,
    ) -> SandboxResult:
        """Run a launch evaluator in ``bwrap`` only with trust, approval and grants.

        Plain ``trusted`` does not auto-enable evaluation: a human-approved,
        single-use approval bound to ``command`` and ``granted_paths`` is consumed
        first, and every mounted path must be covered by a live ``FileGrantBroker``
        read grant (default deny). The same check runs on every entry below a granted
        directory; entries it denies are hidden inside the sandbox.

        The approval binds the *resolved* target of every input, so the requester
        must record ``os.path.realpath`` values in ``granted_paths``. Repointing a
        symlinked input after approval is refused, and only those targets are mounted.
        """
        assert_operation_allowed(self.trust_state, LAUNCH_EVAL_ACTION)

        # Resolve once: grant check, approval hash and mounts all use the same targets.
        resolved_paths = [Path(os.path.realpath(path)) for path in granted_paths]
        roots: list[Path] = []
        for path, resolved in zip(granted_paths, resolved_paths, strict=True):
            # The requested name must be allowed, and so must the exact target that is mounted.
            for candidate in (path, resolved):
                decision = self._grants.check_access(client_id, candidate, "read")
                if not decision.allowed:
                    raise WorkspaceAccessError(
                        f"No file grant covers sandbox path: {decision.reason}"
                    )
            grant = (
                self._grants.get_grant(decision.grant_id) if decision.grant_id is not None else None
            )
            if grant is None:
                raise WorkspaceAccessError("Grant vanished while resolving sandbox path")
            roots.extend(grant.allowed_roots)

        self._approvals.consume_approval(
            approval_id,
            checkout_id=self._checkout_id,
            target_id=target_id,
            classification=classification,
            actor=actor,
            action=LAUNCH_EVAL_ACTION,
            revision=revision,
            args={
                "command": list(command),
                "granted_paths": sorted(str(p) for p in resolved_paths),
            },
        )
        # Trust may have been revoked while consuming; never execute on a stale decision.
        assert_operation_allowed(self.trust_state, LAUNCH_EVAL_ACTION)

        base = policy_template or SandboxPolicy()
        policy = dataclasses.replace(
            base,
            granted_ro_paths=tuple(resolved_paths),
            allowed_roots=tuple(dict.fromkeys(roots)),
            is_excluded=lambda path: not self._grants.check_access(client_id, path, "read").allowed,
        )
        return run_sandboxed(policy, command, bwrap_bin=bwrap_bin)
