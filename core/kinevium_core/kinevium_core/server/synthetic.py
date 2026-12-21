"""Phase 0 offline synthetic ROS 2 graph generator (design §"Where to start", D68, D70).

Produces a valid SystemModel that opens without Git, an AI client, a connected
robot, or permission to execute project code. Deliberately includes:
- An untrusted workspace with no Git repositories.
- A recorded target and recorded execution environment.
- Two revisions of the same ``source_id`` (D68) and a runtime instance whose
  provenance revision is intentionally unresolved.
- A topic carrying two conflicting interface variants without silent merge.
"""

from __future__ import annotations

from typing import Final

from kinevium_core.model.schema import (
    MODEL_SCHEMA_VERSION,
    Association,
    DeclaredEndpoint,
    Dependency,
    DomainContext,
    Endpoint,
    Evidence,
    ExecutionEnvironment,
    InterfaceVariant,
    Issue,
    Revision,
    RuntimeInstance,
    SourceImplementation,
    SystemModel,
    Target,
    Topic,
    Workspace,
)
from kinevium_core.protocol.messages import DeltaMessage, DeltaOp

SYNTHETIC_EPOCH: Final[float] = 1734796800.0
SYNTHETIC_WORKSPACE_ID: Final[str] = "ws-demo"
SYNTHETIC_TARGET_ID: Final[str] = "target-recorded-demo"
SYNTHETIC_ENV_ID: Final[str] = "env-recorded-demo"
SYNTHETIC_CONTEXT_ID: Final[str] = "ctx-demo-0"


def build_synthetic_model(*, t: float = SYNTHETIC_EPOCH) -> SystemModel:
    """Build the Phase 0 offline synthetic ROS 2 SystemModel."""
    workspace = Workspace(
        id=SYNTHETIC_WORKSPACE_ID,
        checkout_id="chk-synthetic-offline-001",
        root=None,
        repositories=[],
        source_ids=["src-lidar-driver", "src-perception", "src-nav-bridge"],
        trust_state="untrusted",
        policy_id=None,
    )

    revisions = {
        "rev-v1": Revision(id="rev-v1", repo_id=None, branch=None, commit=None, dirty=False),
        "rev-v2": Revision(id="rev-v2", repo_id=None, branch=None, commit=None, dirty=False),
    }

    target = Target(
        id=SYNTHETIC_TARGET_ID,
        label="Offline Synthetic ROS 2 Demo",
        kind="recorded",
        environment="recorded",
        host_hint=None,
        capabilities=["inspect", "replay_readonly"],
        policy_id=None,
        environment_id=SYNTHETIC_ENV_ID,
        agent_compatibility="not_required",
    )

    environment = ExecutionEnvironment(
        id=SYNTHETIC_ENV_ID,
        target_id=SYNTHETIC_TARGET_ID,
        kind="recorded",
        identity_hint="synthetic-fixture-v1",
        distro="jazzy",
        rmw="rmw_fastrtps_cpp",
        overlay_hash=None,
        capabilities=["passive_inspect"],
        path_policy_id=None,
    )

    context = DomainContext(
        id=SYNTHETIC_CONTEXT_ID,
        target_id=SYNTHETIC_TARGET_ID,
        domain_id=0,
        distro="jazzy",
        rmw="rmw_fastrtps_cpp",
        overlay_hash=None,
        collector_id="synthetic-offline",
        environment_id=SYNTHETIC_ENV_ID,
    )

    sources = {
        "srcver-lidar-v1": SourceImplementation(
            id="srcver-lidar-v1",
            source_id="src-lidar-driver",
            workspace_id=SYNTHETIC_WORKSPACE_ID,
            revision_id="rev-v1",
            package="demo_lidar",
            executable="lidar_driver",
            language="cpp",
            code_hash="sha256:synthetic-lidar-v1",
            files=["demo_lidar/src/lidar_driver.cpp"],
            declared=[
                DeclaredEndpoint(
                    id="decl-lidar-v1-scan",
                    kind="publisher",
                    name_expr='"/scan"',
                    resolved_name="/scan",
                    type_name="sensor_msgs/msg/LaserScan",
                    confidence="static",
                    file="demo_lidar/src/lidar_driver.cpp",
                    line=42,
                    adapter="synthetic",
                )
            ],
            build_status="not_built",
            version_state="baseline",
            structural_summary="Publishes synthetic 2D LaserScan frames on /scan.",
        ),
        "srcver-lidar-v2": SourceImplementation(
            id="srcver-lidar-v2",
            source_id="src-lidar-driver",
            workspace_id=SYNTHETIC_WORKSPACE_ID,
            revision_id="rev-v2",
            package="demo_lidar",
            executable="lidar_driver",
            language="cpp",
            code_hash="sha256:synthetic-lidar-v2",
            files=["demo_lidar/src/lidar_driver.cpp"],
            declared=[
                DeclaredEndpoint(
                    id="decl-lidar-v2-scan",
                    kind="publisher",
                    name_expr='"/scan"',
                    resolved_name="/scan",
                    type_name="sensor_msgs/msg/LaserScan",
                    confidence="static",
                    file="demo_lidar/src/lidar_driver.cpp",
                    line=48,
                    adapter="synthetic",
                )
            ],
            build_status="not_built",
            version_state="revision",
            structural_summary="Updated scan timestamping; still publishes /scan.",
        ),
        "srcver-perception-v1": SourceImplementation(
            id="srcver-perception-v1",
            source_id="src-perception",
            workspace_id=SYNTHETIC_WORKSPACE_ID,
            revision_id="rev-v1",
            package="demo_perception",
            executable="obstacle_detector",
            language="python",
            code_hash="sha256:synthetic-perception-v1",
            files=["demo_perception/obstacle_detector.py"],
            declared=[
                DeclaredEndpoint(
                    id="decl-perc-sub-scan",
                    kind="subscriber",
                    name_expr='"/scan"',
                    resolved_name="/scan",
                    type_name="sensor_msgs/msg/LaserScan",
                    confidence="static",
                    file="demo_perception/obstacle_detector.py",
                    line=19,
                    adapter="synthetic",
                ),
                DeclaredEndpoint(
                    id="decl-perc-pub-obs",
                    kind="publisher",
                    name_expr='"/obstacles"',
                    resolved_name="/obstacles",
                    type_name="demo_msgs/msg/ObstacleArray",
                    confidence="static",
                    file="demo_perception/obstacle_detector.py",
                    line=24,
                    adapter="synthetic",
                ),
            ],
            build_status="not_built",
            version_state="baseline",
            structural_summary="Clusters /scan points and publishes /obstacles.",
        ),
        "srcver-nav-v1": SourceImplementation(
            id="srcver-nav-v1",
            source_id="src-nav-bridge",
            workspace_id=SYNTHETIC_WORKSPACE_ID,
            revision_id="rev-v1",
            package="demo_nav",
            executable="nav_bridge",
            language="python",
            code_hash="sha256:synthetic-nav-v1",
            files=["demo_nav/nav_bridge.py"],
            declared=[
                DeclaredEndpoint(
                    id="decl-nav-sub-obs",
                    kind="subscriber",
                    name_expr='"/obstacles"',
                    resolved_name="/obstacles",
                    type_name="demo_msgs/msg/ObstacleArray",
                    confidence="static",
                    file="demo_nav/nav_bridge.py",
                    line=31,
                    adapter="synthetic",
                )
            ],
            build_status="not_built",
            version_state="baseline",
            structural_summary="Consumes /obstacles for synthetic path checks.",
        ),
    }

    runtime = {
        "rt-lidar": RuntimeInstance(
            id="rt-lidar",
            context_id=SYNTHETIC_CONTEXT_ID,
            target_id=SYNTHETIC_TARGET_ID,
            fqn="/lidar_driver",
            pid=None,
            provenance_revision_id=None,
            presence="recorded",
            first_seen=t,
            last_seen=t,
            evidence=[
                Evidence(
                    kind="synthetic_record",
                    detail="Recorded node without build provenance revision.",
                    observed_at=t,
                    origin="synthetic-offline",
                )
            ],
        ),
        "rt-perception": RuntimeInstance(
            id="rt-perception",
            context_id=SYNTHETIC_CONTEXT_ID,
            target_id=SYNTHETIC_TARGET_ID,
            fqn="/obstacle_detector",
            pid=None,
            provenance_revision_id="rev-v1",
            presence="recorded",
            first_seen=t,
            last_seen=t,
            evidence=[
                Evidence(
                    kind="synthetic_record",
                    detail="Recorded perception node matching baseline rev-v1.",
                    observed_at=t,
                    origin="synthetic-offline",
                )
            ],
        ),
        "rt-nav": RuntimeInstance(
            id="rt-nav",
            context_id=SYNTHETIC_CONTEXT_ID,
            target_id=SYNTHETIC_TARGET_ID,
            fqn="/nav_bridge",
            pid=None,
            provenance_revision_id="rev-v1",
            presence="recorded",
            first_seen=t,
            last_seen=t,
            evidence=[
                Evidence(
                    kind="synthetic_record",
                    detail="Recorded navigation bridge matching baseline rev-v1.",
                    observed_at=t,
                    origin="synthetic-offline",
                )
            ],
        ),
    }

    associations = {
        "assoc-lidar": Association(
            id="assoc-lidar",
            runtime_id="rt-lidar",
            source_id="src-lidar-driver",
            source_version_id=None,
            candidates=["src-lidar-driver"],
            status="unresolved",
            reason=(
                "Multiple revisions exist for src-lidar-driver; runtime provenance "
                "revision is absent (D68)."
            ),
            evidence=[
                Evidence(
                    kind="ambiguity",
                    detail="Both srcver-lidar-v1 and srcver-lidar-v2 declare /scan.",
                    observed_at=t,
                    origin="synthetic-offline",
                )
            ],
        ),
        "assoc-perception": Association(
            id="assoc-perception",
            runtime_id="rt-perception",
            source_id="src-perception",
            source_version_id="srcver-perception-v1",
            candidates=["src-perception"],
            status="inferred",
            reason="Matched topic endpoints and declared package metadata.",
        ),
        "assoc-nav": Association(
            id="assoc-nav",
            runtime_id="rt-nav",
            source_id="src-nav-bridge",
            source_version_id="srcver-nav-v1",
            candidates=["src-nav-bridge"],
            status="verified",
            reason="Verified against synthetic recorded manifest.",
        ),
    }

    interfaces = {
        "iface-laserscan": InterfaceVariant(
            id="iface-laserscan",
            declared_name="sensor_msgs/msg/LaserScan",
            type_hash="RIHS01_synthetic_scan",
            definition_ref="sensor_msgs/msg/LaserScan",
            resolution="resolved",
        ),
        "iface-obstacles-v1": InterfaceVariant(
            id="iface-obstacles-v1",
            declared_name="demo_msgs/msg/ObstacleArray",
            type_hash="RIHS01_synthetic_obs_v1",
            definition_ref="demo_msgs/msg/ObstacleArray@v1",
            resolution="conflicting",
        ),
        "iface-obstacles-v2": InterfaceVariant(
            id="iface-obstacles-v2",
            declared_name="demo_msgs/msg/ObstacleArray",
            type_hash="RIHS01_synthetic_obs_v2",
            definition_ref="demo_msgs/msg/ObstacleArray@v2",
            resolution="conflicting",
        ),
    }

    endpoints = {
        "ep-lidar-pub-scan": Endpoint(
            id="ep-lidar-pub-scan",
            context_id=SYNTHETIC_CONTEXT_ID,
            runtime_id="rt-lidar",
            kind="publisher",
            topic_id="topic-scan",
            interface_id="iface-laserscan",
            qos={"reliability": "best_effort", "durability": "volatile"},
        ),
        "ep-perc-sub-scan": Endpoint(
            id="ep-perc-sub-scan",
            context_id=SYNTHETIC_CONTEXT_ID,
            runtime_id="rt-perception",
            kind="subscriber",
            topic_id="topic-scan",
            interface_id="iface-laserscan",
            qos={"reliability": "best_effort", "durability": "volatile"},
        ),
        "ep-perc-pub-obs": Endpoint(
            id="ep-perc-pub-obs",
            context_id=SYNTHETIC_CONTEXT_ID,
            runtime_id="rt-perception",
            kind="publisher",
            topic_id="topic-obstacles",
            interface_id="iface-obstacles-v1",
            qos={"reliability": "reliable", "durability": "volatile"},
        ),
        "ep-nav-sub-obs": Endpoint(
            id="ep-nav-sub-obs",
            context_id=SYNTHETIC_CONTEXT_ID,
            runtime_id="rt-nav",
            kind="subscriber",
            topic_id="topic-obstacles",
            interface_id="iface-obstacles-v2",
            qos={"reliability": "reliable", "durability": "volatile"},
        ),
    }

    topics = {
        "topic-scan": Topic(
            id="topic-scan",
            context_id=SYNTHETIC_CONTEXT_ID,
            name="/scan",
            interface_ids=["iface-laserscan"],
            endpoint_ids=["ep-lidar-pub-scan", "ep-perc-sub-scan"],
            rate_hz=10.0,
            bytes_per_s=24000.0,
            rate_state="measured",
        ),
        "topic-obstacles": Topic(
            id="topic-obstacles",
            context_id=SYNTHETIC_CONTEXT_ID,
            name="/obstacles",
            interface_ids=["iface-obstacles-v1", "iface-obstacles-v2"],
            endpoint_ids=["ep-perc-pub-obs", "ep-nav-sub-obs"],
            rate_hz=5.0,
            bytes_per_s=4200.0,
            rate_state="measured",
        ),
    }

    dependencies = {
        "dep-perc-scan": Dependency(
            id="dep-perc-scan",
            from_id="srcver-perception-v1",
            to_id="iface-laserscan",
            relation="uses_interface",
            confidence="high",
        )
    }

    issues = {
        "issue-type-conflict": Issue(
            id="issue-type-conflict",
            code="TYPE_CONFLICT",
            severity="error",
            subjects=["topic-obstacles", "iface-obstacles-v1", "iface-obstacles-v2"],
            title="Conflicting interface variants on /obstacles",
            detail=(
                "Publisher /obstacle_detector and subscriber /nav_bridge report "
                "different type hashes for demo_msgs/msg/ObstacleArray."
            ),
            suggested_fix="Align interface definitions and rebuild both packages.",
            evidence=[
                Evidence(
                    kind="type_hash_mismatch",
                    detail="RIHS01_synthetic_obs_v1 != RIHS01_synthetic_obs_v2",
                    observed_at=t,
                    origin="synthetic-offline",
                )
            ],
        ),
        "issue-unresolved-provenance": Issue(
            id="issue-unresolved-provenance",
            code="UNRESOLVED_PROVENANCE",
            severity="warning",
            subjects=["rt-lidar", "assoc-lidar", "srcver-lidar-v1", "srcver-lidar-v2"],
            title="Unresolved source revision for /lidar_driver",
            detail=(
                "Two revisions of src-lidar-driver exist in the workspace, and the "
                "recorded runtime instance carries no provenance revision."
            ),
            suggested_fix="Record build provenance metadata or confirm the revision manually.",
        ),
    }

    model = SystemModel(
        schema_version=MODEL_SCHEMA_VERSION,
        sequence=1,
        t=t,
        workspaces={workspace.id: workspace},
        revisions=revisions,
        targets={target.id: target},
        environments={environment.id: environment},
        contexts={context.id: context},
        sources=sources,
        runtime=runtime,
        associations=associations,
        interfaces=interfaces,
        endpoints=endpoints,
        topics=topics,
        dependencies=dependencies,
        issues=issues,
    )
    errors = model.validate_references()
    if errors:
        raise ValueError("Synthetic model failed validation: " + "; ".join(errors))
    return model


def build_synthetic_delta(
    model: SystemModel,
    stream_id: str,
    *,
    t: float | None = None,
) -> tuple[SystemModel, DeltaMessage]:
    """Advance the synthetic model by one deterministic sequence step and emit a DeltaMessage."""
    prev_seq = model.sequence
    next_seq = prev_seq + 1
    next_t = model.t + 1.0 if t is None else t

    updated = model.model_copy(deep=True)
    scan = updated.topics["topic-scan"]
    current_rate = scan.rate_hz if scan.rate_hz is not None else 10.0
    scan.rate_hz = 10.5 if current_rate == 10.0 else 10.0
    scan.bytes_per_s = 25200.0 if scan.rate_hz == 10.5 else 24000.0
    updated.sequence = next_seq
    updated.t = next_t

    errors = updated.validate_references()
    if errors:
        raise ValueError("Updated synthetic model failed validation: " + "; ".join(errors))

    delta = DeltaMessage(
        stream_id=stream_id,
        seq=next_seq,
        prev_seq=prev_seq,
        t=next_t,
        ops=[
            DeltaOp(
                op="set",
                collection="topics",
                key="topic-scan",
                value=scan.model_dump(mode="json"),
            )
        ],
    )
    return updated, delta
