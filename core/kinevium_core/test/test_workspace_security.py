from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any

import pytest

from kinevium_core.git_safe import ExcludedPathError
from kinevium_core.sandbox import SandboxPolicy, SandboxResult
from kinevium_core.security import (
    ApprovalBroker,
    ApprovalError,
    ChannelRules,
    ExclusionPolicy,
    FileGrantBroker,
    LocalTrustStore,
    TargetClassification,
    TrustViolationError,
    WorkspaceAccessError,
    WorkspaceSecurity,
)
from kinevium_core.security import workspace as workspace_mod

_CLASSIFICATION = TargetClassification(
    connection="local", environment="development", execution_context="native"
)


def _setup(tmp_path: Path) -> tuple[WorkspaceSecurity, LocalTrustStore, Any, Any, Path, str]:
    ws = tmp_path / "ws"
    ws.mkdir()
    subprocess.run(["git", "init", "-q", str(ws)], check=True)  # noqa: S603, S607
    (ws / "launch.py").write_text("print('x')\n", encoding="utf-8")
    store = LocalTrustStore(tmp_path / "store")
    checkout_id, _ = store.get_workspace_trust(ws)
    grants = FileGrantBroker(checkout_id, ExclusionPolicy.with_defaults(), workspace_root=ws)
    approvals = ApprovalBroker()
    security = WorkspaceSecurity(ws, store, grants, approvals)
    return security, store, grants, approvals, ws, checkout_id


def _approve(approvals: ApprovalBroker, checkout_id: str, command: list[str], paths: list[Path]):
    req = approvals.request_approval(
        checkout_id=checkout_id,
        target_id="local-dev",
        classification=_CLASSIFICATION,
        actor="alice",
        action="launch_eval",
        revision="rev1",
        args={"command": command, "granted_paths": sorted(str(p) for p in paths)},
    )
    return approvals.approve(req.approval_id, approver="alice")


def _call_kwargs(approval_id: str, command: list[str], paths: list[Path]) -> dict[str, Any]:
    return {
        "client_id": "alice",
        "approval_id": approval_id,
        "target_id": "local-dev",
        "classification": _CLASSIFICATION,
        "actor": "alice",
        "revision": "rev1",
        "command": command,
        "granted_paths": paths,
    }


def test_git_reader_is_gated_by_trust_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    security, *_ = _setup(tmp_path)
    seen: list[tuple[str, str]] = []
    real = workspace_mod.assert_operation_allowed

    def spy(state: Any, operation: str) -> None:
        seen.append((state, operation))
        real(state, operation)

    monkeypatch.setattr(workspace_mod, "assert_operation_allowed", spy)
    reader = security.open_git_reader()
    assert reader.repo_root == (tmp_path / "ws").resolve()
    assert seen == [("untrusted", "hardened_git_read")]

    def deny(state: Any, operation: str) -> None:
        raise TrustViolationError("denied")

    monkeypatch.setattr(workspace_mod, "assert_operation_allowed", deny)
    with pytest.raises(TrustViolationError):
        security.open_git_reader()


def test_launch_eval_requires_trust_grant_and_approval_then_revocation_fans_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    security, store, grants, approvals, ws, checkout_id = _setup(tmp_path)
    launch = ws / "launch.py"
    command = ["/usr/bin/python3", str(launch)]
    captured: list[SandboxPolicy] = []

    def fake_run(policy: SandboxPolicy, cmd: Any, **_kw: Any) -> SandboxResult:
        captured.append(policy)
        return SandboxResult(returncode=0, stdout=b"ok", stderr=b"")

    monkeypatch.setattr(workspace_mod, "run_sandboxed", fake_run)

    approval = _approve(approvals, checkout_id, command, [launch])
    kwargs = _call_kwargs(approval.approval_id, command, [launch])

    # Untrusted: launch evaluation is refused before anything else.
    with pytest.raises(TrustViolationError):
        security.run_launch_eval(**kwargs)

    store.set_state(checkout_id, "trusted", actor="alice")

    # Trusted but no file grant: default deny, approval not burned.
    with pytest.raises(WorkspaceAccessError):
        security.run_launch_eval(**kwargs)
    assert captured == []

    grant = grants.grant(client_id="alice", scope_kind="resource", allowed_roots=[ws], mode="read")
    result = security.run_launch_eval(**kwargs)
    assert result.stdout == b"ok"
    assert captured[0].granted_ro_paths == (launch,)
    assert captured[0].allowed_roots == (ws.resolve(),)

    # Approval is single-use.
    with pytest.raises(ApprovalError):
        security.run_launch_eval(**kwargs)

    # Revocation fans out with no test-local wiring.
    approval2 = _approve(approvals, checkout_id, command, [launch])
    store.revoke(checkout_id, actor="alice")
    assert grants.get_grant(grant.grant_id) is not None
    assert grants.get_grant(grant.grant_id).revoked is True  # type: ignore[union-attr]
    stored = approvals.get(approval2.approval_id)
    assert stored is not None and stored.status == "invalidated"
    assert security.trust_state == "untrusted"
    with pytest.raises(TrustViolationError):
        security.run_launch_eval(**_call_kwargs(approval2.approval_id, command, [launch]))


def test_plain_trusted_still_needs_explicit_approval(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    security, store, grants, _approvals, ws, checkout_id = _setup(tmp_path)
    store.set_state(checkout_id, "trusted", actor="alice")
    grants.grant(client_id="alice", scope_kind="resource", allowed_roots=[ws], mode="read")
    monkeypatch.setattr(workspace_mod, "run_sandboxed", lambda *a, **k: pytest.fail("must not run"))
    with pytest.raises(ApprovalError):
        security.run_launch_eval(
            **_call_kwargs("apr_missing", ["/usr/bin/true"], [ws / "launch.py"])
        )


def test_grant_broker_must_match_checkout(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    store = LocalTrustStore(tmp_path / "store")
    other = FileGrantBroker("chk_other", ExclusionPolicy.with_defaults(), workspace_root=ws)
    with pytest.raises(ValueError):
        WorkspaceSecurity(ws, store, other, ApprovalBroker())


def test_directory_grant_applies_exclusions_and_mounts_only_resolved_targets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    security, store, grants, approvals, ws, checkout_id = _setup(tmp_path)
    (ws / ".env").write_text("SYNTHETIC\n", encoding="utf-8")
    link = ws / "current.py"
    link.symlink_to(ws / "launch.py")
    captured: list[SandboxPolicy] = []

    def fake_run(policy: SandboxPolicy, cmd: Any, **_kw: Any) -> SandboxResult:
        captured.append(policy)
        return SandboxResult(returncode=0, stdout=b"", stderr=b"")

    monkeypatch.setattr(workspace_mod, "run_sandboxed", fake_run)
    store.set_state(checkout_id, "trusted", actor="alice")
    grants.grant(client_id="alice", scope_kind="resource", allowed_roots=[ws], mode="read")

    command = ["/usr/bin/true"]
    approval = _approve(approvals, checkout_id, command, [ws])
    security.run_launch_eval(**_call_kwargs(approval.approval_id, command, [ws]))
    is_excluded = captured[0].is_excluded
    assert is_excluded is not None
    assert is_excluded(ws / ".env") is True
    assert is_excluded(ws / "launch.py") is False

    # A symlinked input is mounted as its approved target, never through the link.
    approval = _approve(approvals, checkout_id, command, [ws / "launch.py"])
    security.run_launch_eval(**_call_kwargs(approval.approval_id, command, [link]))
    assert captured[1].granted_ro_paths == (ws / "launch.py",)


def test_symlink_repointed_after_resolution_cannot_mount_an_ungranted_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The grant is checked on the exact file that is mounted, not on the link's new target."""
    security, store, grants, approvals, ws, checkout_id = _setup(tmp_path)
    ungranted = tmp_path / "ungranted.py"
    ungranted.write_text("x\n", encoding="utf-8")
    link = ws / "current.py"
    link.symlink_to(ungranted)
    store.set_state(checkout_id, "trusted", actor="alice")
    grants.grant(client_id="alice", scope_kind="resource", allowed_roots=[ws], mode="read")
    command = ["/usr/bin/true"]
    approval = _approve(approvals, checkout_id, command, [ungranted])

    real_check = grants.check_access

    def check_after_repointing(client_id: str, path: Any, mode: Any, **kwargs: Any) -> Any:
        link.unlink()
        link.symlink_to(ws / "launch.py")
        return real_check(client_id, path, mode, **kwargs)

    monkeypatch.setattr(grants, "check_access", check_after_repointing)
    monkeypatch.setattr(workspace_mod, "run_sandboxed", lambda *a, **k: pytest.fail("mounted"))
    with pytest.raises(WorkspaceAccessError):
        security.run_launch_eval(**_call_kwargs(approval.approval_id, command, [link]))


def _git(ws: Path, *args: str) -> None:
    """Run Git without the developer's configuration or ``GIT_*`` variables."""
    env = {
        "PATH": os.environ.get("PATH", os.defpath),
        "HOME": str(ws.parent),
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_CONFIG_NOSYSTEM": "1",
    }
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    subprocess.run(  # noqa: S603
        ["git", *identity, *args],  # noqa: S607
        cwd=ws,
        env=env,
        check=True,
        capture_output=True,
    )


def _commit_folder_then_replace_it_with_a_link(ws: Path, folder: str) -> None:
    """Commit ``folder/config`` with a canary, then commit ``folder`` as a link to ``public``."""
    (ws / folder).mkdir(parents=True)
    (ws / folder / "config").write_text("CANARY\n", encoding="utf-8")
    (ws / "public").mkdir()
    (ws / "public" / "readme").write_text("hello\n", encoding="utf-8")
    _git(ws, "add", "-A")
    _git(ws, "commit", "-q", "-m", "folder")
    _git(ws, "rm", "-r", "-q", folder)
    (ws / folder).parent.mkdir(parents=True, exist_ok=True)
    (ws / folder).symlink_to(ws / "public")
    _git(ws, "add", "-A")
    _git(ws, "commit", "-q", "-m", "link")


@pytest.mark.parametrize("folder", [".ssh", "nested/.aws"])
def test_git_history_exclusions_ignore_links_in_the_working_tree(
    tmp_path: Path, folder: str
) -> None:
    security, _store, _grants, _approvals, ws, _checkout_id = _setup(tmp_path)
    _commit_folder_then_replace_it_with_a_link(ws, folder)
    reader = security.open_git_reader()

    with pytest.raises(ExcludedPathError):
        reader.read_blob(f"HEAD~1:{folder}/config")
    with pytest.raises(ExcludedPathError):
        reader.rev_parse(f"HEAD~1:{folder}/config")
    with pytest.raises(ExcludedPathError):
        reader.diff("HEAD~1", "HEAD", path=f"{folder}/config")
    assert "CANARY" not in reader.diff("HEAD~1", "HEAD")
    assert "CANARY" not in reader.diff("HEAD~1")
    assert all(folder not in entry.path for entry in reader.list_tree("HEAD~1"))
    assert reader.read_blob("HEAD~1:public/readme") == b"hello\n"


def test_git_history_allow_list_applies_to_the_recorded_path(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    _git(ws, "init", "-q")
    _commit_folder_then_replace_it_with_a_link(ws, "private")
    store = LocalTrustStore(tmp_path / "store")
    checkout_id, _ = store.get_workspace_trust(ws)
    policy = ExclusionPolicy.with_defaults(indexing=ChannelRules(allow_paths=("public/**",)))
    grants = FileGrantBroker(checkout_id, policy, workspace_root=ws)
    reader = WorkspaceSecurity(ws, store, grants, ApprovalBroker()).open_git_reader()

    with pytest.raises(ExcludedPathError):
        reader.read_blob("HEAD~1:private/config")
    assert "CANARY" not in reader.diff("HEAD~1", "HEAD")
    assert reader.read_blob("HEAD~1:public/readme") == b"hello\n"


def test_git_history_still_refuses_a_path_that_now_links_to_an_excluded_folder(
    tmp_path: Path,
) -> None:
    security, _store, _grants, _approvals, ws, _checkout_id = _setup(tmp_path)
    _commit_folder_then_replace_it_with_a_link(ws, "docs")
    reader = security.open_git_reader()
    assert reader.read_blob("HEAD~1:docs/config") == b"CANARY\n"

    (ws / ".ssh").mkdir()
    (ws / "docs").unlink()
    (ws / "docs").symlink_to(ws / ".ssh")
    with pytest.raises(ExcludedPathError):
        reader.read_blob("HEAD~1:docs/config")
