"""Canonical SystemModel schema (design §6.4, D67–D69).

Pydantic v2 models are the single source of truth; JSON Schema and TypeScript
definitions are generated from these classes by ``scripts/generate_protocol.py``.
"""

from __future__ import annotations

from typing import Any, Final, Literal

from pydantic import BaseModel, Field

MODEL_SCHEMA_VERSION: Final[int] = 1

TrustState = Literal["untrusted", "trusted", "trusted_with_integrations"]
TargetKind = Literal["unknown", "local", "remote", "recorded"]
TargetEnvironment = Literal["unknown", "development", "simulation", "hardware", "recorded"]
ExecutionEnvironmentKind = Literal["native", "container", "remote", "recorded"]
InterfaceResolution = Literal["resolved", "definition_only", "unresolved", "conflicting"]
AssociationStatus = Literal["verified", "inferred", "manual", "unresolved"]
IssueSeverity = Literal["error", "warning", "info"]

ModelCollection = Literal[
    "workspaces",
    "repositories",
    "revisions",
    "targets",
    "environments",
    "contexts",
    "sources",
    "runtime",
    "associations",
    "interfaces",
    "endpoints",
    "topics",
    "dependencies",
    "changes",
    "issues",
]

_WORKSPACE_LOCAL_FIELDS: Final[frozenset[str]] = frozenset(
    {"checkout_id", "root", "trust_state", "policy_id"}
)
_REPOSITORY_LOCAL_FIELDS: Final[frozenset[str]] = frozenset({"root"})


class Repository(BaseModel):
    """Repository associated with a workspace."""

    id: str
    workspace_id: str
    root: str
    branch: str | None = None
    commit: str | None = None
    dirty: bool = False


class Workspace(BaseModel):
    """Portable project identity paired with optional local checkout metadata (D67)."""

    id: str
    checkout_id: str | None = None  # local only, omit from portable exports
    root: str | None = None  # local only, omit from portable exports
    repositories: list[str] = Field(default_factory=list)
    source_ids: list[str] = Field(default_factory=list)
    trust_state: TrustState = "untrusted"
    policy_id: str | None = None

    def to_portable_dict(self) -> dict[str, Any]:
        """Return a JSON-ready portable copy omitting local checkout and trust fields (D67)."""
        return self.model_dump(mode="json", exclude=set(_WORKSPACE_LOCAL_FIELDS))


class Revision(BaseModel):
    """Repository commit and working-tree snapshot identity."""

    id: str
    repo_id: str | None = None
    branch: str | None = None
    commit: str | None = None
    working_tree_hash: str | None = None
    dirty: bool = False


class Target(BaseModel):
    """Execution target with independent connection kind and environment class (D69)."""

    id: str
    label: str
    kind: TargetKind
    environment: TargetEnvironment = "unknown"
    host_hint: str | None = None
    capabilities: list[str] = Field(default_factory=list)
    policy_id: str | None = None
    environment_id: str | None = None
    agent_compatibility: str = "unknown"


class ExecutionEnvironment(BaseModel):
    """Native, container, remote, or recorded execution context."""

    id: str
    target_id: str | None = None
    kind: ExecutionEnvironmentKind
    identity_hint: str | None = None
    distro: str | None = None
    rmw: str | None = None
    overlay_hash: str | None = None
    capabilities: list[str] = Field(default_factory=list)
    path_policy_id: str | None = None


class DomainContext(BaseModel):
    """Collector's ROS distro, domain, RMW, overlay, and target scope."""

    id: str
    target_id: str | None = None
    domain_id: int
    distro: str
    rmw: str | None = None
    overlay_hash: str | None = None
    collector_id: str
    environment_id: str | None = None


class Evidence(BaseModel):
    """Supporting evidence attached to runtime observations, associations, or issues."""

    kind: str
    detail: str
    path: str | None = None
    line: int | None = None
    observed_at: float | None = None
    origin: str | None = None


class InterfaceVariant(BaseModel):
    """ROS interface definition and resolution status."""

    id: str
    declared_name: str
    type_hash: str | None = None
    definition_ref: str | None = None
    resolution: InterfaceResolution


class DeclaredEndpoint(BaseModel):
    """Statically declared endpoint extracted from source code or launch files."""

    id: str
    kind: str
    name_expr: str
    resolved_name: str | None = None
    type_name: str | None = None
    confidence: str
    file: str
    line: int
    adapter: str


class SourceImplementation(BaseModel):
    """Versioned source implementation record indexed by SourceVersionId (D68)."""

    id: str  # SourceVersionId
    source_id: str  # stable SourceId
    workspace_id: str
    revision_id: str
    package: str | None = None
    executable: str | None = None
    component_class: str | None = None
    language: str = "unknown"
    code_hash: str | None = None
    files: list[str] = Field(default_factory=list)
    declared: list[DeclaredEndpoint] = Field(default_factory=list)
    build_status: str = "unknown"
    version_state: str = "unknown"
    structural_summary: str = ""
    semantic_summary_ref: str | None = None


class RuntimeInstance(BaseModel):
    """Observed lifecycle instance within a scoped DomainContext."""

    id: str
    context_id: str
    target_id: str | None = None
    fqn: str
    pid: int | None = None
    agent_instance_id: str | None = None
    container_id: str | None = None
    provenance_revision_id: str | None = None
    presence: str
    managed_state: str | None = None
    first_seen: float
    last_seen: float
    evidence: list[Evidence] = Field(default_factory=list)


class Association(BaseModel):
    """Link between a RuntimeInstance and a SourceId / optional SourceVersionId (D68)."""

    id: str
    runtime_id: str
    source_id: str | None = None
    source_version_id: str | None = None
    candidates: list[str] = Field(default_factory=list)  # candidate SourceIds
    status: AssociationStatus
    evidence: list[Evidence] = Field(default_factory=list)
    reason: str | None = None


class Endpoint(BaseModel):
    """Observed runtime publisher, subscriber, service, or action endpoint."""

    id: str
    context_id: str
    runtime_id: str | None = None
    candidate_runtime_ids: list[str] = Field(default_factory=list)
    gid: str | None = None
    kind: str
    topic_id: str | None = None
    interface_id: str | None = None
    qos: dict[str, Any] | None = None
    evidence: list[Evidence] = Field(default_factory=list)


class Topic(BaseModel):
    """Scoped topic preserving every observed interface variant (no silent normalization)."""

    id: str
    context_id: str
    name: str
    interface_ids: list[str] = Field(default_factory=list)
    endpoint_ids: list[str] = Field(default_factory=list)
    rate_hz: float | None = None
    bytes_per_s: float | None = None
    rate_state: str = "unmeasured"
    last_sample_ref: str | None = None


class Dependency(BaseModel):
    """Directed dependency edge separate from the dataflow graph."""

    id: str
    from_id: str
    to_id: str
    relation: str
    confidence: str
    evidence: list[Evidence] = Field(default_factory=list)


class Change(BaseModel):
    """Recorded operation or source/build/runtime change entry."""

    id: str
    t: float
    actor: str | None = None
    origin: str
    op: str
    reason: str | None = None
    revision_id: str | None = None
    repo_id: str | None = None
    source_ids: list[str] = Field(default_factory=list)
    status: str
    operation_id: str | None = None


class Issue(BaseModel):
    """Diagnostic health-check finding scoped to affected entity IDs."""

    id: str
    code: str
    severity: IssueSeverity
    subjects: list[str]
    title: str
    detail: str
    suggested_fix: str
    evidence: list[Evidence] = Field(default_factory=list)


class SystemModel(BaseModel):
    """Canonical KINEVIUM graph and workspace model (§6.4).

    ``sources`` is keyed by ``SourceVersionId`` so multiple revisions of the same
    stable ``source_id`` coexist without overwriting each other (D68).
    """

    schema_version: int = MODEL_SCHEMA_VERSION
    sequence: int = 0
    t: float
    workspaces: dict[str, Workspace] = Field(default_factory=dict)
    repositories: dict[str, Repository] = Field(default_factory=dict)
    revisions: dict[str, Revision] = Field(default_factory=dict)
    targets: dict[str, Target] = Field(default_factory=dict)
    environments: dict[str, ExecutionEnvironment] = Field(default_factory=dict)
    contexts: dict[str, DomainContext] = Field(default_factory=dict)
    sources: dict[str, SourceImplementation] = Field(default_factory=dict)  # by SourceVersionId
    runtime: dict[str, RuntimeInstance] = Field(default_factory=dict)
    associations: dict[str, Association] = Field(default_factory=dict)
    interfaces: dict[str, InterfaceVariant] = Field(default_factory=dict)
    endpoints: dict[str, Endpoint] = Field(default_factory=dict)
    topics: dict[str, Topic] = Field(default_factory=dict)
    dependencies: dict[str, Dependency] = Field(default_factory=dict)
    changes: dict[str, Change] = Field(default_factory=dict)
    issues: dict[str, Issue] = Field(default_factory=dict)

    def to_portable_dict(self) -> dict[str, Any]:
        """Export model metadata without local-only checkout, root, or workspace trust fields."""
        data: dict[str, Any] = self.model_dump(mode="json")
        for ws in data.get("workspaces", {}).values():
            for field in _WORKSPACE_LOCAL_FIELDS:
                ws.pop(field, None)
        for repo in data.get("repositories", {}).values():
            for field in _REPOSITORY_LOCAL_FIELDS:
                repo.pop(field, None)
        return data

    def validate_references(self) -> list[str]:
        """Verify dict-key/ID consistency and detect dangling internal references."""
        errors: list[str] = []

        collections: dict[str, dict[str, Any]] = {
            "workspaces": self.workspaces,
            "repositories": self.repositories,
            "revisions": self.revisions,
            "targets": self.targets,
            "environments": self.environments,
            "contexts": self.contexts,
            "sources": self.sources,
            "runtime": self.runtime,
            "associations": self.associations,
            "interfaces": self.interfaces,
            "endpoints": self.endpoints,
            "topics": self.topics,
            "dependencies": self.dependencies,
            "changes": self.changes,
            "issues": self.issues,
        }
        for name, mapping in collections.items():
            for key, item in mapping.items():
                if item.id != key:
                    errors.append(f"{name}[{key!r}]: id {item.id!r} does not match dict key")

        def check_ref(
            collection: str,
            owner_key: str,
            field: str,
            ref: str | None,
            target_collection: str,
            target_map: dict[str, Any],
        ) -> None:
            if ref is not None and ref not in target_map:
                errors.append(
                    f"{collection}[{owner_key!r}].{field}: "
                    f"dangling {target_collection} reference {ref!r}"
                )

        for key, ws in self.workspaces.items():
            for repo_id in ws.repositories:
                check_ref(
                    "workspaces", key, "repositories", repo_id, "repositories", self.repositories
                )

        for key, repo in self.repositories.items():
            check_ref(
                "repositories",
                key,
                "workspace_id",
                repo.workspace_id,
                "workspaces",
                self.workspaces,
            )

        for key, rev in self.revisions.items():
            check_ref("revisions", key, "repo_id", rev.repo_id, "repositories", self.repositories)

        for key, target in self.targets.items():
            check_ref(
                "targets",
                key,
                "environment_id",
                target.environment_id,
                "environments",
                self.environments,
            )

        for key, env in self.environments.items():
            check_ref("environments", key, "target_id", env.target_id, "targets", self.targets)

        for key, ctx in self.contexts.items():
            check_ref("contexts", key, "target_id", ctx.target_id, "targets", self.targets)
            check_ref(
                "contexts",
                key,
                "environment_id",
                ctx.environment_id,
                "environments",
                self.environments,
            )

        for key, src in self.sources.items():
            check_ref(
                "sources", key, "workspace_id", src.workspace_id, "workspaces", self.workspaces
            )
            check_ref("sources", key, "revision_id", src.revision_id, "revisions", self.revisions)

        for key, rt in self.runtime.items():
            check_ref("runtime", key, "context_id", rt.context_id, "contexts", self.contexts)
            check_ref("runtime", key, "target_id", rt.target_id, "targets", self.targets)
            check_ref(
                "runtime",
                key,
                "provenance_revision_id",
                rt.provenance_revision_id,
                "revisions",
                self.revisions,
            )

        for key, assoc in self.associations.items():
            check_ref("associations", key, "runtime_id", assoc.runtime_id, "runtime", self.runtime)
            check_ref(
                "associations",
                key,
                "source_version_id",
                assoc.source_version_id,
                "sources",
                self.sources,
            )
            if assoc.source_version_id is not None and assoc.source_version_id in self.sources:
                matched = self.sources[assoc.source_version_id]
                if assoc.source_id is not None and matched.source_id != assoc.source_id:
                    errors.append(
                        f"associations[{key!r}]: source_id {assoc.source_id!r} does not match "
                        f"sources[{assoc.source_version_id!r}].source_id {matched.source_id!r}"
                    )

        for key, ep in self.endpoints.items():
            check_ref("endpoints", key, "context_id", ep.context_id, "contexts", self.contexts)
            check_ref("endpoints", key, "runtime_id", ep.runtime_id, "runtime", self.runtime)
            for cand_id in ep.candidate_runtime_ids:
                check_ref(
                    "endpoints", key, "candidate_runtime_ids", cand_id, "runtime", self.runtime
                )
            check_ref("endpoints", key, "topic_id", ep.topic_id, "topics", self.topics)
            check_ref(
                "endpoints", key, "interface_id", ep.interface_id, "interfaces", self.interfaces
            )

        for key, topic in self.topics.items():
            check_ref("topics", key, "context_id", topic.context_id, "contexts", self.contexts)
            for iface_id in topic.interface_ids:
                check_ref("topics", key, "interface_ids", iface_id, "interfaces", self.interfaces)
            for ep_id in topic.endpoint_ids:
                check_ref("topics", key, "endpoint_ids", ep_id, "endpoints", self.endpoints)

        for key, change in self.changes.items():
            check_ref(
                "changes", key, "revision_id", change.revision_id, "revisions", self.revisions
            )
            check_ref("changes", key, "repo_id", change.repo_id, "repositories", self.repositories)

        return errors
