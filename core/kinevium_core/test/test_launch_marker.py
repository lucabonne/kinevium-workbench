"""E05 (Phase 0): a marker-creating launch file through the real ``WorkspaceSecurity``."""

from __future__ import annotations

import ast
import hashlib
import json
import os
import runpy
import secrets
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from kinevium_core.sandbox import (
    SandboxResult,
    SandboxUnavailableError,
    probe_bwrap_isolation,
)
from kinevium_core.sandbox import bwrap as bwrap_mod
from kinevium_core.security import (
    ApprovalBroker,
    ApprovalError,
    ExclusionPolicy,
    FileGrantBroker,
    LocalTrustStore,
    TargetClassification,
    TrustViolationError,
    WorkspaceAccessError,
    WorkspaceSecurity,
)
from kinevium_core.security import workspace as workspace_mod

FIXTURE = Path(__file__).parents[3] / "tests/verification/launch_marker/marker.launch.py"
SANDBOX_PYTHON = os.path.realpath("/usr/bin/python3")
_CLASSIFICATION = TargetClassification(
    connection="local", environment="development", execution_context="native"
)
_EVALUATOR = """
import json, os, runpy, sys
path = sys.argv[1]
result = runpy.run_path(path)["generate_launch_description"]()
result["visible"] = os.listdir(os.path.dirname(path))
print(json.dumps(result))
"""


@dataclass
class _Flow:
    security: WorkspaceSecurity
    trust: LocalTrustStore
    grants: FileGrantBroker
    approvals: ApprovalBroker
    ws: Path
    link: Path
    target: Path
    marker_name: str
    spawns: list[tuple[str, ...]]

    @property
    def command(self) -> list[str]:
        # The sandbox only contains the resolved input, so the command names it.
        return [SANDBOX_PYTHON, "-I", "-c", _EVALUATOR, str(self.target)]

    def approve(self) -> str:
        request = self.approvals.request_approval(
            checkout_id=self.security.checkout_id,
            target_id="local-dev",
            classification=_CLASSIFICATION,
            actor="alice",
            action="launch_eval",
            revision="rev1",
            args={"command": self.command, "granted_paths": [str(self.target)]},
        )
        return self.approvals.approve(request.approval_id, approver="alice").approval_id

    def evaluate(self, approval_id: str, **extra: Any) -> SandboxResult:
        return self.security.run_launch_eval(
            client_id="alice",
            approval_id=approval_id,
            target_id="local-dev",
            classification=_CLASSIFICATION,
            actor="alice",
            revision="rev1",
            command=self.command,
            granted_paths=[self.link],
            **extra,
        )

    def trust_workspace(self) -> None:
        self.trust.set_state(self.security.checkout_id, "trusted", actor="alice")

    def assert_no_marker(self) -> None:
        assert list(self.ws.rglob(self.marker_name)) == []
        assert not (Path("/tmp") / self.marker_name).exists()  # noqa: S108


def _setup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _Flow:
    ws = tmp_path / "ws"
    (ws / "launch").mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(ws)], check=True)  # noqa: S603, S607
    marker_id = secrets.token_hex(8)
    source = FIXTURE.read_text(encoding="utf-8").replace("__MARKER_ID__", marker_id)
    target = ws / "launch" / "real.launch.py"
    target.write_text(source, encoding="utf-8")
    (ws / "launch" / "other.launch.py").write_text(source, encoding="utf-8")
    link = ws / "launch" / "current.launch.py"
    link.symlink_to(target.name)

    trust = LocalTrustStore(tmp_path / "store")
    checkout_id, _ = trust.get_workspace_trust(ws)
    grants = FileGrantBroker(checkout_id, ExclusionPolicy.with_defaults(), workspace_root=ws)
    approvals = ApprovalBroker()
    security = WorkspaceSecurity(ws, trust, grants, approvals)

    # Spy on, but do not replace, the real sandbox runner.
    spawns: list[tuple[str, ...]] = []
    real_run = workspace_mod.run_sandboxed

    def spy(policy: Any, command: Any, **kwargs: Any) -> SandboxResult:
        spawns.append(tuple(command))
        return real_run(policy, command, **kwargs)

    monkeypatch.setattr(workspace_mod, "run_sandboxed", spy)
    return _Flow(
        security,
        trust,
        grants,
        approvals,
        ws.resolve(),
        link,
        target.resolve(),
        f"kinevium-launch-executed-{marker_id}",
        spawns,
    )


def _grant_input(flow: _Flow) -> str:
    return flow.grants.grant(
        client_id="alice", scope_kind="resource", allowed_roots=[flow.link], mode="read"
    ).grant_id


def test_fixture_creates_marker_when_executed(tmp_path: Path) -> None:
    """Positive control: without it, "no marker" would prove nothing."""
    marker_id = secrets.token_hex(8)
    copy = tmp_path / "copy.launch.py"
    copy.write_text(
        FIXTURE.read_text(encoding="utf-8").replace("__MARKER_ID__", marker_id), encoding="utf-8"
    )
    namespace = runpy.run_path(str(copy))
    try:
        assert len(namespace["written"]) == 2
        assert all(Path(p).exists() for p in namespace["written"])
    finally:
        for path in namespace["written"]:
            Path(path).unlink()


def test_static_reading_never_executes_the_launch_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    flow = _setup(tmp_path, monkeypatch)
    data = flow.link.read_bytes()
    assert hashlib.sha256(data).hexdigest()
    tree = ast.parse(data, filename=str(flow.link))
    assert any(
        isinstance(node, ast.FunctionDef) and node.name == "generate_launch_description"
        for node in tree.body
    )
    flow.assert_no_marker()
    assert flow.spawns == []


def test_refused_without_trust_grant_or_approval(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    flow = _setup(tmp_path, monkeypatch)
    approval = flow.approve()
    _grant_input(flow)
    with pytest.raises(TrustViolationError):
        flow.evaluate(approval)

    flow.trust_workspace()
    flow.grants.revoke_for_checkout(flow.security.checkout_id)
    with pytest.raises(WorkspaceAccessError):
        flow.evaluate(approval)

    _grant_input(flow)
    with pytest.raises(ApprovalError):
        flow.evaluate("apr_missing")
    assert flow.spawns == []
    flow.assert_no_marker()


@pytest.mark.parametrize("grant_whole_directory", [False, True])
def test_repointed_input_is_refused_before_spawn(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, grant_whole_directory: bool
) -> None:
    flow = _setup(tmp_path, monkeypatch)
    flow.trust_workspace()
    if grant_whole_directory:
        flow.grants.grant(
            client_id="alice", scope_kind="resource", allowed_roots=[flow.ws], mode="read"
        )
    else:
        _grant_input(flow)
    approval = flow.approve()
    flow.link.unlink()
    flow.link.symlink_to("other.launch.py")

    # A file grant no longer covers the new target; a directory grant still does,
    # so there the approval (bound to the old target) must refuse.
    with pytest.raises(ApprovalError if grant_whole_directory else WorkspaceAccessError):
        flow.evaluate(approval)
    assert flow.spawns == []
    flow.assert_no_marker()


@pytest.mark.parametrize("failure", ["probe_fails", "bwrap_missing"])
def test_unavailable_sandbox_refuses_without_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    flow = _setup(tmp_path, monkeypatch)
    flow.trust_workspace()
    _grant_input(flow)
    approval = flow.approve()

    extra: dict[str, Any] = {}
    if failure == "bwrap_missing":
        extra["bwrap_bin"] = str(tmp_path / "no-bwrap")
    else:
        unavailable = bwrap_mod.BwrapProbeResult(available=False, reason="forced unavailable")
        monkeypatch.setattr(bwrap_mod, "probe_bwrap_isolation", lambda _bin=None: unavailable)

    def forbid_popen(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("no process may start without the sandbox")

    monkeypatch.setattr(bwrap_mod.subprocess, "Popen", forbid_popen)
    with pytest.raises(SandboxUnavailableError):
        flow.evaluate(approval, **extra)
    assert len(flow.spawns) == 1
    flow.assert_no_marker()


def test_real_bwrap_evaluation_then_revocation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    probe = probe_bwrap_isolation()
    if not probe.available:
        if os.environ.get("KINEVIUM_REQUIRE_BWRAP") == "1":
            pytest.fail(f"KINEVIUM_REQUIRE_BWRAP=1 but isolation is unavailable: {probe.reason}")
        pytest.skip(f"Real bwrap isolation unavailable on this host: {probe.reason}")

    flow = _setup(tmp_path, monkeypatch)
    flow.trust_workspace()
    grant_id = _grant_input(flow)

    result = flow.evaluate(flow.approve())
    assert result.returncode == 0, result.stderr.decode(errors="replace")
    report = json.loads(result.stdout)
    # It ran (the private tmpfs marker), seeing only the approved input.
    assert str(Path("/tmp") / flow.marker_name) in report["markers_written"]  # noqa: S108
    assert set(report["visible"]) <= {flow.target.name, flow.marker_name}
    assert "other.launch.py" not in report["visible"]
    flow.assert_no_marker()

    approval = flow.approve()
    assert flow.grants.revoke_grant(grant_id)
    with pytest.raises(WorkspaceAccessError):
        flow.evaluate(approval)

    _grant_input(flow)
    approval = flow.approve()
    flow.trust.revoke(flow.security.checkout_id, actor="alice")
    with pytest.raises(TrustViolationError):
        flow.evaluate(approval)
    assert len(flow.spawns) == 1
    flow.assert_no_marker()
