from __future__ import annotations

import hashlib
import json
import multiprocessing
import os
import shutil
import stat
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from kinevium_core.security import (
    MAX_APPROVAL_TTL_SECONDS,
    ApprovalBroker,
    ApprovalError,
    ChannelRules,
    ExclusionPolicy,
    FileGrantBroker,
    LocalTrustStore,
    LockMetadata,
    StaleLockError,
    TargetClassification,
    TrustViolationError,
    WorkspaceBusyError,
    WorkspaceWriterLock,
    assert_operation_allowed,
    compute_operation_hash,
    derive_checkout_id,
    effective_policy,
    inspect_stale_lock,
    resolve_canonical_lock_key,
)
from kinevium_core.security import trust as trust_mod


class _ManualClock:
    def __init__(self, start: datetime | None = None) -> None:
        self.now = start or datetime(2026, 12, 21, 12, 0, 0, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: int) -> None:
        self.now = self.now + timedelta(seconds=seconds)


def _create_mock_git_repo_and_worktree(base: Path) -> tuple[Path, Path]:
    """Create a main Git repo and linked worktree using pure file writes (no git CLI)."""
    main_repo = base / "repo"
    git_dir = main_repo / ".git"
    wt_admin = git_dir / "worktrees" / "wt1"
    worktree = base / "wt1"

    (git_dir / "objects").mkdir(parents=True)
    wt_admin.mkdir(parents=True)
    worktree.mkdir(parents=True)

    (git_dir / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
    (wt_admin / "commondir").write_text("../..\n", encoding="utf-8")
    (worktree / ".git").write_text(f"gitdir: {wt_admin}\n", encoding="utf-8")
    return main_repo, worktree


def _hold_lock_worker(
    resource_path: str,
    lock_store_dir: str,
    actor: str,
    operation_id: str,
    acquired_event: Any,
    release_event: Any,
) -> None:
    lock = WorkspaceWriterLock(Path(resource_path), Path(lock_store_dir), actor, operation_id)
    with lock:
        acquired_event.set()
        release_event.wait(timeout=10.0)


def _remote_hardware_container() -> TargetClassification:
    return TargetClassification(
        connection="remote",
        environment="hardware",
        execution_context="container",
        container_id="cid_arm_01",
        container_image="registry.example/robot:v1.0",
    )


class _ActuatorDouble:
    """Test double ensuring zero physical actuation when approvals are rejected."""

    def __init__(self, broker: ApprovalBroker) -> None:
        self.broker = broker
        self.actuations: list[str] = []

    def execute(
        self,
        approval_id: str,
        *,
        checkout_id: str,
        target_id: str,
        classification: TargetClassification,
        actor: str,
        action: str,
        revision: str,
        args: dict[str, Any],
        nonce: str | None = None,
    ) -> None:
        self.broker.consume_approval(
            approval_id,
            checkout_id=checkout_id,
            target_id=target_id,
            classification=classification,
            actor=actor,
            action=action,
            revision=revision,
            args=args,
            nonce=nonce,
        )
        self.actuations.append(action)


def test_d67_aliases_share_checkout_and_lock_clone_starts_untrusted(tmp_path: Path) -> None:
    # Regression scenario #1 (D67):
    # Two aliases share CheckoutId & writer lock; linked worktrees share the lock;
    # a cloned/copied directory gets a new CheckoutId, starts untrusted, ignores
    # .kinevium/ spoofing, and inherits zero grants/approvals/recovery locks.
    repo, worktree = _create_mock_git_repo_and_worktree(tmp_path)
    (repo / "src").mkdir()
    (repo / "src" / "node.py").write_text("print('ok')\n", encoding="utf-8")

    # Attempt to spoof trust inside portable .kinevium/ metadata.
    kinevium_dir = repo / ".kinevium"
    kinevium_dir.mkdir()
    (kinevium_dir / "trust.json").write_text(
        json.dumps({"trust_state": "trusted_with_integrations"}),
        encoding="utf-8",
    )
    (kinevium_dir / "kinevium.yaml").write_text(
        "trust_state: trusted_with_integrations\n",
        encoding="utf-8",
    )

    alias_one = tmp_path / "alias_one"
    alias_two = tmp_path / "alias_two"
    alias_one.symlink_to(repo)
    alias_two.symlink_to(repo)

    wt_alias = tmp_path / "wt_alias"
    wt_alias.symlink_to(worktree)

    store_dir = tmp_path / "local_store"
    lock_dir = tmp_path / "lock_store"

    chk_one = derive_checkout_id(alias_one, store_dir)
    chk_two = derive_checkout_id(alias_two, store_dir)
    chk_real = derive_checkout_id(repo, store_dir)
    assert chk_one == chk_two == chk_real

    # Store and salt permissions must be strictly owner-only.
    assert stat.S_IMODE(os.lstat(store_dir).st_mode) == 0o700
    assert stat.S_IMODE(os.lstat(store_dir / "checkout_salt").st_mode) == 0o600

    trust_store = LocalTrustStore(store_dir)
    assert trust_store.get_state(chk_one) == "untrusted"

    # Promote original checkout and issue a grant + approval.
    trust_store.set_state(chk_one, "trusted_with_integrations", actor="operator")
    assert trust_store.get_state(chk_two) == "trusted_with_integrations"

    policy = ExclusionPolicy.with_defaults()
    orig_grants = FileGrantBroker(chk_one, policy, workspace_root=repo)
    orig_grants.grant(
        client_id="mcp_client",
        scope_kind="resource",
        allowed_roots=(repo / "src",),
        mode="read",
    )
    assert orig_grants.check_access("mcp_client", repo / "src" / "node.py", "read").allowed

    approvals = ApprovalBroker()
    target = TargetClassification(
        connection="local",
        environment="development",
        execution_context="native",
    )
    orig_approval = approvals.request_approval(
        checkout_id=chk_one,
        target_id="tgt_local",
        classification=target,
        actor="mcp_client",
        action="build",
        revision="rev_1",
        args={"pkg": "demo"},
    )
    approvals.approve(orig_approval.approval_id, approver="operator")

    # Both aliases and linked worktrees share the exact same canonical writer lock.
    key_repo, _ = resolve_canonical_lock_key(alias_one)
    key_wt, _ = resolve_canonical_lock_key(wt_alias)
    assert key_repo == key_wt

    with WorkspaceWriterLock(alias_one, lock_dir, actor="window-1", operation_id="op-1"):
        with pytest.raises(WorkspaceBusyError) as exc_alias:
            WorkspaceWriterLock(
                alias_two, lock_dir, actor="window-2", operation_id="op-2"
            ).acquire()
        assert exc_alias.value.active_actor == "window-1"
        assert exc_alias.value.active_operation_id == "op-1"

        with pytest.raises(WorkspaceBusyError) as exc_wt:
            WorkspaceWriterLock(
                wt_alias, lock_dir, actor="worktree-writer", operation_id="op-3"
            ).acquire()
        assert exc_wt.value.active_actor == "window-1"
        assert exc_wt.value.active_operation_id == "op-1"

    # Clone/copy the workspace directory (keeps spoofed .kinevium/ files).
    clone = tmp_path / "repo_clone"
    shutil.copytree(repo, clone)

    chk_clone = derive_checkout_id(clone, store_dir)
    assert chk_clone != chk_one
    assert trust_store.get_state(chk_clone) == "untrusted"

    # Clone inherits zero grants, zero approvals, and does not share the writer lock.
    assert not orig_grants.check_access(
        "mcp_client", clone / "src" / "node.py", "read", checkout_id=chk_clone
    ).allowed
    clone_grants = FileGrantBroker(chk_clone, policy, workspace_root=clone)
    assert not clone_grants.check_access("mcp_client", clone / "src" / "node.py", "read").allowed

    with pytest.raises(ApprovalError):
        approvals.consume_approval(
            orig_approval.approval_id,
            checkout_id=chk_clone,
            target_id="tgt_local",
            classification=target,
            actor="mcp_client",
            action="build",
            revision="rev_1",
            args={"pkg": "demo"},
        )

    # Clone can acquire its own independent lock because its .git inode/path differ.
    with (
        WorkspaceWriterLock(repo, lock_dir, actor="orig", operation_id="op-orig"),
        WorkspaceWriterLock(clone, lock_dir, actor="clone", operation_id="op-clone"),
    ):
        pass

    # Revoking original checkout resets state and fires callbacks.
    revoked_events: list[str] = []
    trust_store.register_revocation_callback(revoked_events.append)
    trust_store.register_revocation_callback(lambda cid: orig_grants.revoke_for_checkout(cid))
    trust_store.register_revocation_callback(lambda cid: approvals.invalidate_for_checkout(cid))

    trust_store.revoke(chk_one, actor="operator")
    assert trust_store.get_state(chk_one) == "untrusted"
    assert revoked_events == [chk_one]
    assert not orig_grants.check_access("mcp_client", repo / "src" / "node.py", "read").allowed
    rec = approvals.get(orig_approval.approval_id)
    assert rec is not None and rec.status == "invalidated"


def test_store_dirs_rejected_inside_workspace_or_kinevium(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    with pytest.raises(ValueError, match="inside the workspace"):
        derive_checkout_id(ws, ws / "store")
    with pytest.raises(ValueError, match="inside the workspace"):
        derive_checkout_id(ws, ws / ".kinevium" / "local")
    with pytest.raises(ValueError, match="\\.kinevium"):
        LocalTrustStore(tmp_path / ".kinevium" / "local")
    with pytest.raises(ValueError, match="inside the workspace"):
        WorkspaceWriterLock(ws, ws / "locks", actor="a", operation_id="1")


def test_trust_state_operation_gate_and_ai_restriction(tmp_path: Path) -> None:
    store = LocalTrustStore(tmp_path / "store")
    with pytest.raises(PermissionError):
        store.set_state("chk_1", "trusted", actor="ai", actor_is_ai=True)

    for allowed_op in ("inspect", "static_index", "preview", "hardened_git_read"):
        assert_operation_allowed("untrusted", allowed_op)
    for blocked_op in ("build", "test", "git_hook", "plugin", "launch_eval", "mcp_access"):
        with pytest.raises(TrustViolationError):
            assert_operation_allowed("untrusted", blocked_op)

    assert_operation_allowed("trusted", "build")
    assert_operation_allowed("trusted", "git_hook")
    with pytest.raises(TrustViolationError):
        assert_operation_allowed("trusted", "mcp_access")

    assert_operation_allowed("trusted_with_integrations", "mcp_access")
    with pytest.raises(TrustViolationError):
        assert_operation_allowed("trusted_with_integrations", "unregistered_op")


def test_d69_remote_hardware_in_container_and_approval_invalidation() -> None:
    # Regression scenario #3 (D69):
    # All restrictions apply simultaneously; unknown/ambiguous permits inspection only;
    # changing connection, target, environment, container, or revision invalidates approval.
    cls = _remote_hardware_container()
    pol = effective_policy(cls)
    assert not pol.inspect_only
    assert pol.requires_authenticated_agent
    assert pol.no_general_remote_shell
    assert pol.requires_per_operation_approval
    assert pol.stop_is_mutation
    assert pol.requires_explicit_container_identity
    assert pol.no_docker_socket_for_ai
    assert "remote_authenticated_agent" in pol.restrictions
    assert "hardware_per_operation_approval" in pol.restrictions
    assert "container_explicit_identity" in pol.restrictions

    for ambiguous in (
        TargetClassification(
            connection="unknown", environment="hardware", execution_context="container"
        ),
        TargetClassification(
            connection="remote", environment="unknown", execution_context="container"
        ),
        TargetClassification(
            connection="remote", environment="hardware", execution_context="unknown"
        ),
        TargetClassification(
            connection="recorded", environment="hardware", execution_context="container"
        ),
    ):
        amb_pol = effective_policy(ambiguous)
        assert amb_pol.inspect_only
        broker = ApprovalBroker()
        with pytest.raises(ApprovalError, match="inspection only"):
            broker.request_approval(
                checkout_id="chk_1",
                target_id="tgt_hw",
                classification=ambiguous,
                actor="agent",
                action="launch",
                revision="rev_1",
                args={"pkg": "arm"},
            )

    clock = _ManualClock()
    broker = ApprovalBroker(clock=clock)
    actuator = _ActuatorDouble(broker)
    base_args = {"launch": "arm.launch.py", "speed": 0.2}

    # Changing connection, environment, execution_context, container_id, or revision
    # each invalidate a pending/approved request with zero actuation.
    changes = [
        ("connection", cls.model_copy(update={"connection": "local"}), "rev_1"),
        ("environment", cls.model_copy(update={"environment": "simulation"}), "rev_1"),
        ("execution_context", cls.model_copy(update={"execution_context": "native"}), "rev_1"),
        ("container_id", cls.model_copy(update={"container_id": "cid_arm_02"}), "rev_1"),
        ("container_image", cls.model_copy(update={"container_image": "robot:v2"}), "rev_1"),
        ("revision", cls, "rev_2"),
    ]
    for label, new_cls, new_rev in changes:
        req = broker.request_approval(
            checkout_id="chk_1",
            target_id="tgt_hw",
            classification=cls,
            actor="agent",
            action="launch",
            revision="rev_1",
            args=base_args,
            reason=f"change-{label}",
        )
        broker.approve(req.approval_id, approver="operator")
        invalidated = broker.invalidate_on_context_change(
            "tgt_hw", new_classification=new_cls, new_revision=new_rev
        )
        assert req.approval_id in invalidated
        updated = broker.get(req.approval_id)
        assert updated is not None and updated.status == "invalidated"
        with pytest.raises(ApprovalError):
            actuator.execute(
                req.approval_id,
                checkout_id="chk_1",
                target_id="tgt_hw",
                classification=new_cls,
                actor="agent",
                action="launch",
                revision=new_rev,
                args=base_args,
            )

    assert actuator.actuations == []

    # Target change without prior invalidate_on_context_change still fails on consume.
    req_tgt = broker.request_approval(
        checkout_id="chk_1",
        target_id="tgt_hw_a",
        classification=cls,
        actor="agent",
        action="launch",
        revision="rev_1",
        args=base_args,
    )
    broker.approve(req_tgt.approval_id, approver="operator")
    with pytest.raises(ApprovalError):
        actuator.execute(
            req_tgt.approval_id,
            checkout_id="chk_1",
            target_id="tgt_hw_b",
            classification=cls,
            actor="agent",
            action="launch",
            revision="rev_1",
            args=base_args,
        )
    assert actuator.actuations == []


def test_approval_hash_replay_tamper_expiry_and_no_secret_storage() -> None:
    clock = _ManualClock()
    broker = ApprovalBroker(clock=clock)
    cls = _remote_hardware_container()

    with pytest.raises(ValueError, match="between 1 and 600"):
        broker.request_approval(
            checkout_id="chk_1",
            target_id="tgt_1",
            classification=cls,
            actor="agent",
            action="publish",
            revision="r1",
            args={},
            ttl_seconds=MAX_APPROVAL_TTL_SECONDS + 1,
        )

    args = {
        "topic": "/cmd_vel",
        "api_key": "sk-secret-key-should-never-be-stored",
        "note": "Bearer eyJhbGciOiJIUzI1NiJ9.secret",
    }
    req = broker.request_approval(
        checkout_id="chk_1",
        target_id="tgt_1",
        classification=cls,
        actor="agent",
        action="publish",
        revision="r1",
        args=args,
        ttl_seconds=600,
    )

    # Zero secret values stored in approval record JSON.
    dumped = req.model_dump_json()
    assert "sk-secret-key-should-never-be-stored" not in dumped
    assert "eyJhbGciOiJIUzI1NiJ9" not in dumped
    assert req.redacted_args["topic"] == "/cmd_vel"
    assert req.redacted_args["api_key"] == "[REDACTED]"
    assert req.redacted_args["note"] == "[REDACTED]"

    # Verify exact canonical SHA-256 operation_hash preimage.
    canonical_args = json.dumps(args, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    expected_preimage = json.dumps(
        [
            "chk_1",
            "tgt_1",
            "remote",
            "hardware",
            "container",
            "agent",
            "publish",
            "r1",
            canonical_args,
            req.nonce,
        ],
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )
    assert req.operation_hash == hashlib.sha256(expected_preimage.encode("utf-8")).hexdigest()
    assert req.operation_hash == compute_operation_hash(
        checkout_id="chk_1",
        target_id="tgt_1",
        classification=cls,
        actor="agent",
        action="publish",
        revision="r1",
        exact_args_canonical_json=canonical_args,
        nonce=req.nonce,
    )

    # AI cannot approve its own request.
    with pytest.raises(ApprovalError):
        broker.approve(req.approval_id, approver="agent", actor_is_ai=True)

    broker.approve(req.approval_id, approver="operator")

    # Tampered arg and tampered nonce are rejected.
    with pytest.raises(ApprovalError, match="hash mismatch"):
        broker.consume_approval(
            req.approval_id,
            checkout_id="chk_1",
            target_id="tgt_1",
            classification=cls,
            actor="agent",
            action="publish",
            revision="r1",
            args={**args, "topic": "/unsafe"},
        )
    with pytest.raises(ApprovalError, match="nonce mismatch"):
        broker.consume_approval(
            req.approval_id,
            checkout_id="chk_1",
            target_id="tgt_1",
            classification=cls,
            actor="agent",
            action="publish",
            revision="r1",
            args=args,
            nonce="wrong-nonce",
        )

    # Valid exact consumption succeeds once; replay is rejected.
    executed = broker.consume_approval(
        req.approval_id,
        checkout_id="chk_1",
        target_id="tgt_1",
        classification=cls,
        actor="agent",
        action="publish",
        revision="r1",
        args=args,
        nonce=req.nonce,
    )
    assert executed.status == "executed"
    with pytest.raises(ApprovalError, match="already been consumed"):
        broker.consume_approval(
            req.approval_id,
            checkout_id="chk_1",
            target_id="tgt_1",
            classification=cls,
            actor="agent",
            action="publish",
            revision="r1",
            args=args,
            nonce=req.nonce,
        )

    # Expired approval is rejected.
    exp_req = broker.request_approval(
        checkout_id="chk_1",
        target_id="tgt_1",
        classification=cls,
        actor="agent",
        action="stop",
        revision="r1",
        args={"node": "/ctrl"},
        ttl_seconds=60,
    )
    broker.approve(exp_req.approval_id, approver="operator")
    clock.advance(60)
    with pytest.raises(ApprovalError, match="expired"):
        broker.consume_approval(
            exp_req.approval_id,
            checkout_id="chk_1",
            target_id="tgt_1",
            classification=cls,
            actor="agent",
            action="stop",
            revision="r1",
            args={"node": "/ctrl"},
        )


def test_exclusions_defaults_deny_wins_symlinks_and_independent_channels(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    outside = tmp_path / "outside.txt"
    ws.mkdir()
    outside.write_text("TOP_SECRET", encoding="utf-8")

    (ws / ".env").write_text("TOKEN=supersecret\n", encoding="utf-8")
    (ws / "server.key").write_text("PRIVATE KEY\n", encoding="utf-8")
    (ws / "src").mkdir()
    (ws / "src" / "main.py").write_text("print('hi')\n", encoding="utf-8")
    (ws / "src" / "escape").symlink_to(outside)
    (ws / "src" / "to_env").symlink_to(ws / ".env")
    (ws / "fake.key").symlink_to(ws / "src" / "main.py")

    policy = ExclusionPolicy.with_defaults()
    for rel in (
        ".env",
        ".env.production",
        "keys/client.pem",
        "server.key",
        "id_rsa",
        "id_rsa.pub",
        "id_ed25519_work",
        ".ssh/config",
        "nested/.gnupg/pubring.kbx",
        ".aws/credentials",
        ".netrc",
        ".git-credentials",
        "service_credentials.json",
        ".kinevium/local/journal.db",
        "build/out.o",
        "install/setup.bash",
        "log/latest.log",
        "__pycache__/mod.pyc",
        "src/pkg/__pycache__/x.pyc",
    ):
        assert not policy.check_path("ai_access", ws, rel).allowed, rel

    # Symlink escapes, traversal, symlinks to excluded files, and excluded link names blocked.
    assert not policy.check_path("ai_access", ws, "src/escape").allowed
    assert not policy.check_path("ai_access", ws, "src/to_env").allowed
    assert not policy.check_path("ai_access", ws, "fake.key").allowed
    assert not policy.check_path("ai_access", ws, "../outside.txt").allowed
    assert not policy.check_path("ai_access", ws, "src/main.py\x00.txt").allowed
    assert policy.check_path("ai_access", ws, "src/main.py").allowed

    # Deny always wins over allow (and conservative defaults remain enforced in with_defaults).
    allow_override = ExclusionPolicy.with_defaults(
        ai_access=ChannelRules(
            allow_paths=(".env", "src/**"),
            deny_paths=("src/secret.py",),
        )
    )
    assert not allow_override.check_path("ai_access", ws, ".env").allowed
    assert not allow_override.check_path("ai_access", ws, "src/secret.py").allowed
    assert allow_override.check_path("ai_access", ws, "src/main.py").allowed

    # Independent channels: denying ai_access does NOT block indexing, and vice versa.
    independent = ExclusionPolicy.with_defaults(
        ai_access=ChannelRules(deny_paths=("src/secret.py",)),
        indexing=ChannelRules(deny_paths=("index_only_secret/**",)),
        recording=ChannelRules(deny_topics=("/private/*",)),
        export=ChannelRules(deny_parameters=("/robot/auth_*",), deny_log_streams=("security",)),
    )
    assert not independent.check_path("ai_access", ws, "src/secret.py").allowed
    assert independent.check_path("indexing", ws, "src/secret.py").allowed
    assert not independent.check_path("indexing", ws, "index_only_secret/a.py").allowed
    assert independent.check_path("ai_access", ws, "index_only_secret/a.py").allowed

    assert not independent.check_topic("recording", "/private/cam").allowed
    assert independent.check_topic("indexing", "/private/cam").allowed
    assert not independent.check_parameter("export", "/robot/auth_token").allowed
    assert independent.check_parameter("indexing", "/robot/auth_token").allowed
    assert not independent.check_log_stream("export", "security").allowed
    assert independent.check_log_stream("recording", "security").allowed

    # Zero-leakage derived redaction.
    redacted = policy.redact_derived_item("ai_access", ".env", "API_KEY=leak-me-not")
    assert redacted == "[excluded by policy: ai_access]"
    assert "leak-me-not" not in redacted
    assert (
        policy.redact_derived_item(
            "ai_access",
            "summary_of_env",
            "contains secret",
            workspace_root=ws,
            source_paths=("src/to_env",),
        )
        == "[excluded by policy: ai_access]"
    )
    assert (
        policy.redact_derived_item("ai_access", "public_summary", "ROS node summary")
        == "ROS node summary"
    )


def test_grants_default_deny_session_worktree_hardlinks_and_revocation(tmp_path: Path) -> None:
    ws = tmp_path / "workspace"
    wt = tmp_path / "session_wt"
    other_wt = tmp_path / "other_session_wt"
    for d in (ws / "src", wt / "src", other_wt / "src"):
        d.mkdir(parents=True)

    (ws / "src" / "user.py").write_text("user", encoding="utf-8")
    (ws / ".env").write_text("SECRET=1", encoding="utf-8")
    (wt / "src" / "agent.py").write_text("agent", encoding="utf-8")
    (wt / ".env").write_text("WT_SECRET=2", encoding="utf-8")
    (wt / "link_to_env").symlink_to(wt / ".env")
    (wt / "link_outside").symlink_to(ws / "src" / "user.py")
    (wt / "hardlink_secret").hardlink_to(ws / ".env")
    (other_wt / "src" / "other.py").write_text("other", encoding="utf-8")

    clock = _ManualClock()
    policy = ExclusionPolicy.with_defaults()
    broker = FileGrantBroker("chk_ws", policy, workspace_root=ws, clock=clock)

    # Default deny.
    assert not broker.check_access("agent_1", wt / "src" / "agent.py", "read").allowed
    assert not broker.check_access("agent_1", wt / "src" / "agent.py", "write").allowed

    # AI self-grant refused.
    with pytest.raises(PermissionError):
        broker.grant(
            client_id="agent_1",
            scope_kind="resource",
            allowed_roots=(ws / "src",),
            mode="read",
            actor_is_ai=True,
        )
    with pytest.raises(PermissionError):
        broker.grant_session_worktree(client_id="agent_1", worktree_root=wt, actor_is_ai=True)

    # One-approval session-worktree grant (D54): read/write inside worktree only.
    wt_grant = broker.grant_session_worktree(client_id="agent_1", worktree_root=wt, ttl_seconds=120)
    assert broker.check_access("agent_1", wt / "src" / "agent.py", "read").allowed
    assert broker.check_access("agent_1", wt / "src" / "agent.py", "write").allowed
    assert broker.check_access("agent_1", wt / "src" / "new_file.py", "write").allowed

    # Exclusions, symlinks, and hardlinks remain blocked inside the worktree.
    assert not broker.check_access("agent_1", wt / ".env", "read").allowed
    assert not broker.check_access("agent_1", wt / "link_to_env", "read").allowed
    assert not broker.check_access("agent_1", wt / "link_outside", "read").allowed
    assert not broker.check_access("agent_1", wt / "hardlink_secret", "read").allowed

    # Outside worktree (user checkout and other sessions) remains denied.
    assert not broker.check_access("agent_1", ws / "src" / "user.py", "read").allowed
    assert not broker.check_access("agent_1", other_wt / "src" / "other.py", "read").allowed

    # Resource grant strictly separates read and write.
    read_grant = broker.grant(
        client_id="agent_1",
        scope_kind="resource",
        allowed_roots=(ws / "src" / "user.py",),
        mode="read",
        ttl_seconds=120,
    )
    assert broker.check_access("agent_1", ws / "src" / "user.py", "read").allowed
    assert not broker.check_access("agent_1", ws / "src" / "user.py", "write").allowed

    # Derived summary allowed while granted and excluded for sensitive sources.
    assert broker.check_derived_access(
        "agent_1",
        "user_diff",
        source_paths=(ws / "src" / "user.py",),
    ).allowed
    assert not broker.check_derived_access(
        "agent_1",
        "env_diff",
        source_paths=(wt / ".env",),
    ).allowed

    # Revoking blocks subsequent reads, writes, and derived summaries immediately.
    assert broker.revoke_grant(read_grant.grant_id)
    assert not broker.check_access("agent_1", ws / "src" / "user.py", "read").allowed
    assert not broker.check_derived_access(
        "agent_1",
        "user_diff",
        source_paths=(ws / "src" / "user.py",),
    ).allowed

    # Expiry blocks session worktree grant.
    clock.advance(120)
    assert not broker.check_access("agent_1", wt / "src" / "agent.py", "read").allowed
    assert broker.get_grant(wt_grant.grant_id) is not None


def test_interprocess_flock_contention(tmp_path: Path) -> None:
    repo, worktree = _create_mock_git_repo_and_worktree(tmp_path)
    lock_dir = tmp_path / "locks"
    alias = tmp_path / "repo_alias"
    alias.symlink_to(repo)

    ctx = multiprocessing.get_context("spawn")
    acquired = ctx.Event()
    release = ctx.Event()
    proc = ctx.Process(
        target=_hold_lock_worker,
        args=(str(repo), str(lock_dir), "child-proc", "op-child-1", acquired, release),
    )
    proc.start()
    try:
        assert acquired.wait(timeout=5.0), "Child process failed to acquire writer lock"
        with pytest.raises(WorkspaceBusyError) as exc_info:
            WorkspaceWriterLock(
                alias, lock_dir, actor="parent-proc", operation_id="op-parent-1"
            ).acquire()
        assert exc_info.value.active_actor == "child-proc"
        assert exc_info.value.active_operation_id == "op-child-1"
        assert exc_info.value.active_pid == proc.pid

        # Linked worktree also contends against child process.
        with pytest.raises(WorkspaceBusyError):
            WorkspaceWriterLock(
                worktree, lock_dir, actor="parent-wt", operation_id="op-parent-2"
            ).acquire()

        # Live held lock is never treated as stale.
        live_report = inspect_stale_lock(alias, lock_dir, reconcile_callback=lambda _: True)
        assert live_report.is_held
        assert not live_report.is_stale
        assert not live_report.cleared
    finally:
        release.set()
        proc.join(timeout=5.0)
    assert proc.exitcode == 0

    # Once child exits and releases flock, parent acquires cleanly.
    with WorkspaceWriterLock(alias, lock_dir, actor="parent-proc", operation_id="op-parent-3"):
        pass


def test_stale_lock_requires_explicit_reconciliation(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    lock_dir = tmp_path / "locks"

    lock = WorkspaceWriterLock(ws, lock_dir, actor="crashed-proc", operation_id="op-crash")
    meta = lock.acquire()
    lock_path = lock.lock_path
    lock.release()

    # Simulate crash leaving dead-PID metadata behind after kernel released flock.
    dead_meta = LockMetadata(
        pid=999_999_999,
        checkout_id=meta.checkout_id,
        actor="crashed-proc",
        operation_id="op-crash",
        started_at=meta.started_at,
        canonical_resource=meta.canonical_resource,
    )
    lock_path.write_text(dead_meta.model_dump_json(), encoding="utf-8")

    # Without callback: never blindly clears.
    report = inspect_stale_lock(ws, lock_dir)
    assert report.exists
    assert not report.is_held
    assert report.is_stale
    assert report.pid_alive is False
    assert report.requires_reconciliation
    assert not report.cleared
    assert lock_path.read_text(encoding="utf-8")

    # A new writer may not take the lock over either, and must leave the evidence in place.
    successor = WorkspaceWriterLock(ws, lock_dir, actor="next", operation_id="op-next")
    with pytest.raises(StaleLockError) as stale:
        successor.acquire()
    assert stale.value.stale_lock.operation_id == "op-crash"
    assert not successor.is_held
    assert "op-crash" in lock_path.read_text(encoding="utf-8")

    # Callback refusing reconciliation: still not cleared.
    refused = inspect_stale_lock(ws, lock_dir, reconcile_callback=lambda _: False)
    assert refused.is_stale
    assert not refused.cleared
    assert lock_path.read_text(encoding="utf-8")

    # Callback confirming reconciliation clears stale metadata.
    seen: list[LockMetadata] = []

    def _reconcile(found: LockMetadata) -> bool:
        seen.append(found)
        return True

    cleared = inspect_stale_lock(ws, lock_dir, reconcile_callback=_reconcile)
    assert len(seen) == 1 and seen[0].operation_id == "op-crash"
    assert not cleared.is_stale
    assert cleared.cleared
    assert lock_path.read_text(encoding="utf-8") == ""
    assert successor.acquire().operation_id == "op-next"
    successor.release()

    # A PID that the system gave to another process must not block the lock for ever.
    reused_pid = dead_meta.model_copy(update={"pid": os.getpid()})
    lock_path.write_text(reused_pid.model_dump_json(), encoding="utf-8")
    with pytest.raises(StaleLockError):
        successor.acquire()
    report = inspect_stale_lock(ws, lock_dir, reconcile_callback=lambda _: True)
    assert report.pid_alive is True and report.cleared
    with successor:
        assert successor.is_held


def test_replacement_directory_does_not_inherit_trust(tmp_path: Path) -> None:
    """D67, T-010: a new directory that reuses the inode of a trusted one is untrusted."""
    store = LocalTrustStore(tmp_path / "store")
    workspace = tmp_path / "ws"
    reused = 0
    for _ in range(10):
        workspace.mkdir()
        inode = workspace.stat().st_ino
        checkout_id, _state = store.get_workspace_trust(workspace)
        store.set_state(checkout_id, "trusted", actor="alice")
        assert store.get_workspace_trust(workspace) == (checkout_id, "trusted")
        workspace.rmdir()
        time.sleep(0.02)  # birth times have the resolution of the kernel tick
        workspace.mkdir()
        reused += workspace.stat().st_ino == inode
        replacement_id, state = store.get_workspace_trust(workspace)
        assert (replacement_id != checkout_id, state) == (True, "untrusted")
        workspace.rmdir()
    if reused == 0:
        pytest.skip("this filesystem did not reuse an inode, so nothing was proven")


def test_checkout_identity_depends_on_birth_time_and_fails_closed_without_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store_dir = tmp_path / "store"
    workspace = tmp_path / "ws"
    workspace.mkdir()

    monkeypatch.setattr(trust_mod, "_directory_birth_time", lambda _fd: "1.000000001")
    first = derive_checkout_id(workspace, store_dir)
    assert derive_checkout_id(workspace, store_dir) == first
    monkeypatch.setattr(trust_mod, "_directory_birth_time", lambda _fd: "1.000000002")
    assert derive_checkout_id(workspace, store_dir) != first

    # Without a birth time the identity, and so any trust, ends with the process.
    monkeypatch.setattr(trust_mod, "_directory_birth_time", lambda _fd: None)
    this_process = derive_checkout_id(workspace, store_dir)
    assert derive_checkout_id(workspace, store_dir) == this_process
    monkeypatch.setattr(trust_mod, "_PROCESS_NONCE", "another-process")
    assert derive_checkout_id(workspace, store_dir) != this_process


def _write_trust_records(store_dir: Path, prefix: str, count: int) -> None:
    store = LocalTrustStore(store_dir)
    for index in range(count):
        store.set_state(f"{prefix}{index}", "trusted", actor="alice")
        store.revoke(f"{prefix}{index}", actor="alice")


def test_concurrent_trust_changes_are_not_lost(tmp_path: Path) -> None:
    """A write from another process must never undo a revocation."""
    store_dir = tmp_path / "store"
    LocalTrustStore(store_dir)
    context = multiprocessing.get_context("spawn")
    workers = [
        context.Process(target=_write_trust_records, args=(store_dir, prefix, 15))
        for prefix in ("a", "b", "c")
    ]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(timeout=60)
        assert worker.exitcode == 0
    store = LocalTrustStore(store_dir)
    records = [store.get_record(f"{prefix}{i}") for prefix in "abc" for i in range(15)]
    assert [record.state if record else None for record in records] == ["untrusted"] * 45


@pytest.mark.parametrize(
    "rel",
    ["a\nb/.ssh/config", "a\nb/.aws/config", ".ssh/x\ny", "a\nb/__pycache__/m.pyc", "build/x\ny"],
)
def test_exclusions_apply_to_names_with_line_breaks(tmp_path: Path, rel: str) -> None:
    """Linux allows line breaks in names, so ``**`` has to match them too."""
    ws = tmp_path / "ws"
    target = ws / rel
    target.parent.mkdir(parents=True)
    target.write_text("CANARY\n", encoding="utf-8")
    policy = ExclusionPolicy.with_defaults()
    broker = FileGrantBroker("checkout", policy, workspace_root=ws)
    broker.grant(client_id="ai", scope_kind="resource", allowed_roots=[ws], mode="read")

    assert not policy.check_path("ai_access", ws, target).allowed
    assert not policy.check_path("ai_access", ws, target.parent).allowed
    assert not broker.check_access("ai", target, "read").allowed


def test_deny_rules_match_topics_with_line_breaks() -> None:
    policy = ExclusionPolicy.with_defaults(
        ai_access=ChannelRules(deny_topics=("/private/**",), allow_paths=("public/**",))
    )
    assert not policy.check_topic("ai_access", "/private/a\nb").allowed
    assert policy.check_topic("ai_access", "/public/a\nb").allowed
