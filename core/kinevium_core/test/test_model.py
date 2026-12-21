"""Tests for the canonical SystemModel schema (design §6.4, D67–D69)."""

from __future__ import annotations

from kinevium_core.model import (
    MODEL_SCHEMA_VERSION,
    Association,
    Change,
    DomainContext,
    Endpoint,
    Evidence,
    ExecutionEnvironment,
    InterfaceVariant,
    Repository,
    Revision,
    RuntimeInstance,
    SourceImplementation,
    SystemModel,
    Target,
    Topic,
    Workspace,
)


def _build_base_model() -> SystemModel:
    """Build a valid reference SystemModel containing two revisions of one source."""
    ws = Workspace(
        id="ws-1",
        checkout_id="chk-local-secret-id",
        root="/home/dev/robot_ws",
        repositories=["repo-1"],
        source_ids=["src:nav/controller"],
        trust_state="trusted",
        policy_id="pol-local-1",
    )
    repo = Repository(
        id="repo-1",
        workspace_id="ws-1",
        root="/home/dev/robot_ws/src/nav",
        branch="main",
        commit="aaa111",
        dirty=False,
    )
    rev_main = Revision(
        id="rev-main",
        repo_id="repo-1",
        branch="main",
        commit="aaa111",
        dirty=False,
    )
    rev_feat = Revision(
        id="rev-feat",
        repo_id="repo-1",
        branch="feat/controller-v2",
        commit="bbb222",
        working_tree_hash="wt-hash-123",
        dirty=True,
    )
    env = ExecutionEnvironment(
        id="env-1",
        target_id="tgt-1",
        kind="container",
        identity_hint="docker:sha256:abc",
        distro="jazzy",
        rmw="rmw_fastrtps_cpp",
    )
    target = Target(
        id="tgt-1",
        label="lab-robot",
        kind="remote",
        environment="hardware",
        host_hint="robot.local",
        capabilities=["inspect"],
        policy_id="pol-target-1",
        environment_id="env-1",
    )
    ctx = DomainContext(
        id="ctx-1",
        target_id="tgt-1",
        domain_id=42,
        distro="jazzy",
        rmw="rmw_fastrtps_cpp",
        collector_id="collector-1",
        environment_id="env-1",
    )
    src_v1 = SourceImplementation(
        id="src:nav/controller@rev-main",
        source_id="src:nav/controller",
        workspace_id="ws-1",
        revision_id="rev-main",
        package="nav",
        executable="controller",
        language="python",
        code_hash="hash-v1",
    )
    src_v2 = SourceImplementation(
        id="src:nav/controller@rev-feat",
        source_id="src:nav/controller",
        workspace_id="ws-1",
        revision_id="rev-feat",
        package="nav",
        executable="controller",
        language="python",
        code_hash="hash-v2",
    )
    rt = RuntimeInstance(
        id="rt-1",
        context_id="ctx-1",
        target_id="tgt-1",
        fqn="/nav/controller",
        provenance_revision_id=None,
        presence="running",
        first_seen=100.0,
        last_seen=105.0,
        evidence=[Evidence(kind="dds_discovery", detail="observed FQN")],
    )
    assoc = Association(
        id="assoc-1",
        runtime_id="rt-1",
        source_id="src:nav/controller",
        source_version_id=None,
        candidates=["src:nav/controller"],
        status="unresolved",
        evidence=[Evidence(kind="name_match", detail="multiple revisions present")],
        reason="build provenance unknown",
    )
    return SystemModel(
        schema_version=MODEL_SCHEMA_VERSION,
        sequence=0,
        t=105.0,
        workspaces={ws.id: ws},
        repositories={repo.id: repo},
        revisions={rev_main.id: rev_main, rev_feat.id: rev_feat},
        targets={target.id: target},
        environments={env.id: env},
        contexts={ctx.id: ctx},
        sources={src_v1.id: src_v1, src_v2.id: src_v2},
        runtime={rt.id: rt},
        associations={assoc.id: assoc},
    )


def test_d68_regression_scenario_2_parallel_revisions_unknown_provenance() -> None:
    """Two revisions of one SourceId coexist; unknown runtime provenance stays unresolved."""
    model = _build_base_model()
    assert model.validate_references() == []

    raw_json = model.model_dump_json()
    restored = SystemModel.model_validate_json(raw_json)

    assert restored.validate_references() == []
    assert len(restored.sources) == 2
    assert set(restored.sources.keys()) == {
        "src:nav/controller@rev-main",
        "src:nav/controller@rev-feat",
    }
    assert {s.source_id for s in restored.sources.values()} == {"src:nav/controller"}
    assert {s.revision_id for s in restored.sources.values()} == {"rev-main", "rev-feat"}

    rt = restored.runtime["rt-1"]
    assoc = restored.associations["assoc-1"]
    assert rt.provenance_revision_id is None
    assert assoc.source_id == "src:nav/controller"
    assert assoc.source_version_id is None
    assert assoc.status == "unresolved"
    assert assoc.candidates == ["src:nav/controller"]


def test_topic_retains_multiple_conflicting_interface_ids() -> None:
    model = _build_base_model()
    iface_a = InterfaceVariant(
        id="iface-a",
        declared_name="geometry_msgs/msg/Twist",
        type_hash="hash-a",
        resolution="conflicting",
    )
    iface_b = InterfaceVariant(
        id="iface-b",
        declared_name="geometry_msgs/msg/TwistStamped",
        type_hash="hash-b",
        resolution="conflicting",
    )
    ep_pub = Endpoint(
        id="ep-1",
        context_id="ctx-1",
        runtime_id="rt-1",
        candidate_runtime_ids=["rt-1"],
        kind="publisher",
        topic_id="topic-1",
        interface_id="iface-a",
    )
    ep_sub = Endpoint(
        id="ep-2",
        context_id="ctx-1",
        runtime_id=None,
        candidate_runtime_ids=["rt-1"],
        kind="subscriber",
        topic_id="topic-1",
        interface_id="iface-b",
    )
    topic = Topic(
        id="topic-1",
        context_id="ctx-1",
        name="/cmd_vel",
        interface_ids=["iface-a", "iface-b"],
        endpoint_ids=["ep-1", "ep-2"],
    )
    model.interfaces = {"iface-a": iface_a, "iface-b": iface_b}
    model.endpoints = {"ep-1": ep_pub, "ep-2": ep_sub}
    model.topics = {"topic-1": topic}

    restored = SystemModel.model_validate_json(model.model_dump_json())
    assert restored.validate_references() == []
    assert restored.topics["topic-1"].interface_ids == ["iface-a", "iface-b"]
    assert restored.endpoints["ep-1"].interface_id == "iface-a"
    assert restored.endpoints["ep-2"].interface_id == "iface-b"


def test_target_kind_and_environment_are_independent_d69() -> None:
    default_target = Target(id="t-def", label="unclassified", kind="unknown")
    assert default_target.environment == "unknown"

    hw_target = Target(id="t-hw", label="rover", kind="remote", environment="hardware")
    assert hw_target.kind == "remote"
    assert hw_target.environment == "hardware"


def test_to_portable_dict_omits_checkout_id_root_and_trust_fields_d67() -> None:
    model = _build_base_model()
    ws_portable = model.workspaces["ws-1"].to_portable_dict()
    assert "checkout_id" not in ws_portable
    assert "root" not in ws_portable
    assert "trust_state" not in ws_portable
    assert "policy_id" not in ws_portable
    assert ws_portable["id"] == "ws-1"

    # Re-importing a portable workspace must start untrusted with no checkout_id.
    reimported_ws = Workspace.model_validate(ws_portable)
    assert reimported_ws.checkout_id is None
    assert reimported_ws.root is None
    assert reimported_ws.trust_state == "untrusted"
    assert reimported_ws.policy_id is None

    portable_model = model.to_portable_dict()
    exported_ws = portable_model["workspaces"]["ws-1"]
    assert "checkout_id" not in exported_ws
    assert "root" not in exported_ws
    assert "trust_state" not in exported_ws
    assert "policy_id" not in exported_ws
    assert "root" not in portable_model["repositories"]["repo-1"]
    assert set(portable_model["sources"].keys()) == {
        "src:nav/controller@rev-main",
        "src:nav/controller@rev-feat",
    }
    # Original in-memory model must remain unmodified.
    assert model.workspaces["ws-1"].checkout_id == "chk-local-secret-id"
    assert model.workspaces["ws-1"].trust_state == "trusted"


def test_validate_references_catches_key_mismatch_and_dangling_refs() -> None:
    model = _build_base_model()

    # Dict-key / id mismatch on SourceImplementation.
    wrong_src = model.sources.pop("src:nav/controller@rev-feat")
    model.sources["wrong-key"] = wrong_src

    # Dangling workspace_id, revision_id, target_id, environment_id, context_id.
    model.sources["src:nav/controller@rev-main"].workspace_id = "ws-missing"
    model.sources["src:nav/controller@rev-main"].revision_id = "rev-missing"
    model.targets["tgt-1"].environment_id = "env-missing"
    model.environments["env-1"].target_id = "tgt-missing"
    model.contexts["ctx-1"].target_id = "tgt-missing"
    model.contexts["ctx-1"].environment_id = "env-missing"
    model.runtime["rt-1"].context_id = "ctx-missing"
    model.runtime["rt-1"].target_id = "tgt-missing"
    model.runtime["rt-1"].provenance_revision_id = "rev-missing"

    # Dangling runtime_id and source_version_id on Association.
    model.associations["assoc-1"].runtime_id = "rt-missing"
    model.associations["assoc-1"].source_version_id = "src-ver-missing"

    # Dangling topic_id, interface_id, candidate_runtime_ids, endpoint_ids.
    model.endpoints["ep-1"] = Endpoint(
        id="ep-1",
        context_id="ctx-missing",
        runtime_id="rt-missing",
        candidate_runtime_ids=["rt-cand-missing"],
        kind="publisher",
        topic_id="topic-missing",
        interface_id="iface-missing",
    )
    model.topics["topic-1"] = Topic(
        id="topic-1",
        context_id="ctx-missing",
        name="/broken",
        interface_ids=["iface-missing"],
        endpoint_ids=["ep-missing"],
    )
    model.changes["chg-1"] = Change(
        id="chg-1",
        t=1.0,
        origin="user",
        op="edit",
        revision_id="rev-missing",
        repo_id="repo-missing",
        status="pending",
    )

    errors = model.validate_references()
    joined = "\n".join(errors)
    assert "does not match dict key" in joined
    assert "ws-missing" in joined
    assert "rev-missing" in joined
    assert "env-missing" in joined
    assert "tgt-missing" in joined
    assert "ctx-missing" in joined
    assert "rt-missing" in joined
    assert "src-ver-missing" in joined
    assert "rt-cand-missing" in joined
    assert "topic-missing" in joined
    assert "iface-missing" in joined
    assert "ep-missing" in joined
    assert "repo-missing" in joined


def test_validate_references_catches_association_source_id_mismatch() -> None:
    model = _build_base_model()
    model.associations["assoc-1"].source_id = "src:other/node"
    model.associations["assoc-1"].source_version_id = "src:nav/controller@rev-main"
    errors = model.validate_references()
    assert len(errors) == 1
    assert "does not match" in errors[0]


def test_default_factories_are_isolated() -> None:
    m1 = SystemModel(t=0.0)
    m2 = SystemModel(t=1.0)
    m1.workspaces["ws-a"] = Workspace(id="ws-a")
    assert "ws-a" not in m2.workspaces
    assert m1.workspaces["ws-a"].trust_state == "untrusted"
