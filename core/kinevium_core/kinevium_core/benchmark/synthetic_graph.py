"""Deterministic 500-node / 2,000-edge reference graph (P0-15, E03, design §14.3).

``build_reference_graph`` returns a real :class:`SystemModel` built only from a
``random.Random(seed)`` stream, a fixed timestamp and sorted ids: no uuid, no wall
clock, no environment. Generating twice with the same seed gives an identical model.

Graph projection (the definition the ``nodes`` / ``edges`` counts refer to,
see :func:`project_node_graph`):

* nodes are all ``RuntimeInstance`` ids in ``model.runtime`` (isolated nodes count);
* an edge is a distinct ``(publisher runtime id, subscriber runtime id, topic id)``
  triple: both endpoints are of kind ``publisher`` / ``subscriber``, have a
  ``runtime_id`` and the same ``topic_id``; self pairs are excluded.

Usage::

    python -m kinevium_core.benchmark.synthetic_graph [--seed N] [--check PATH]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
from pathlib import Path
from typing import Any, Final

from kinevium_core.model.schema import (
    DomainContext,
    Endpoint,
    Evidence,
    ExecutionEnvironment,
    InterfaceVariant,
    RuntimeInstance,
    SystemModel,
    Target,
    Topic,
)

DEFAULT_SEED: Final[int] = 20261221
DEFAULT_NODES: Final[int] = 500
DEFAULT_EDGES: Final[int] = 2000
REFERENCE_EPOCH: Final[float] = 1734796800.0
BENCHMARK_DOMAIN_ID: Final[int] = 77
ISOLATED_NODES: Final[int] = 5
FIXTURE_ID: Final[str] = "synthetic_graph_500_2000"

TARGET_ID: Final[str] = "target-synthetic-bench"
ENV_ID: Final[str] = "env-synthetic-bench"
CONTEXT_ID: Final[str] = "ctx-synthetic-bench"
ORIGIN: Final[str] = "synthetic-benchmark"

PROJECTION_DEFINITION: Final[str] = (
    "nodes = sorted ids of model.runtime (isolated nodes included); edges = distinct "
    "(publisher runtime_id, subscriber runtime_id, topic_id) triples where a publisher endpoint "
    "and a subscriber endpoint share topic_id, both have a runtime_id and the two runtime ids "
    "differ."
)

# (namespace, share of nodes, role names)
_NAMESPACES: Final[tuple[tuple[str, float, tuple[str, ...]], ...]] = (
    ("/robot1", 0.28, ("driver", "controller", "estimator", "planner", "monitor")),
    ("/robot2", 0.28, ("driver", "controller", "estimator", "planner", "monitor")),
    ("/sensors", 0.12, ("lidar", "camera", "imu", "gps", "encoder")),
    ("/nav", 0.10, ("costmap", "planner", "behavior", "smoother")),
    ("/perception", 0.08, ("detector", "tracker", "fusion", "segmenter")),
    ("/tools", 0.14, ("logger", "bridge", "viz", "recorder", "diag")),
)
_TYPES: Final[tuple[str, ...]] = (
    "sensor_msgs/msg/LaserScan",
    "sensor_msgs/msg/Image",
    "sensor_msgs/msg/Imu",
    "nav_msgs/msg/Odometry",
    "geometry_msgs/msg/Twist",
    "geometry_msgs/msg/PoseStamped",
    "std_msgs/msg/String",
    "diagnostic_msgs/msg/DiagnosticArray",
    "tf2_msgs/msg/TFMessage",
    "nav_msgs/msg/Path",
    "visualization_msgs/msg/MarkerArray",
    "std_msgs/msg/Float32",
)
_CYCLES: Final[tuple[tuple[str, int], ...]] = (
    ("/robot1", 2),
    ("/robot1", 3),
    ("/robot2", 2),
    ("/robot2", 4),
    ("/nav", 3),
    ("/perception", 2),
)
_CONFLICT_TOPICS: Final[int] = 2


class _Builder:
    def __init__(self, rng: random.Random, nodes: int, edges: int) -> None:
        self.rng = rng
        self.edge_budget = edges
        self.node_ids = [f"rt-{i:04d}" for i in range(nodes)]
        self.node_ns: dict[str, str] = {}
        self.ns_nodes: dict[str, list[str]] = {}
        self.fqns: dict[str, str] = {}
        self._assign_nodes(nodes)
        self.isolated = set(self.node_ids[-ISOLATED_NODES:]) if nodes > ISOLATED_NODES else set()
        self.active = [n for n in self.node_ids if n not in self.isolated]
        self.edges: set[tuple[str, str, str]] = set()
        # topic index -> (name, type_name, publishers, subscribers)
        self.topics: list[tuple[str, str, list[str], list[str]]] = []

    def _assign_nodes(self, nodes: int) -> None:
        counts = [int(nodes * share) for _, share, _ in _NAMESPACES]
        counts[0] += nodes - sum(counts)
        idx = 0
        for (ns, _, roles), count in zip(_NAMESPACES, counts, strict=True):
            members: list[str] = []
            for k in range(count):
                nid = self.node_ids[idx]
                idx += 1
                self.node_ns[nid] = ns
                self.fqns[nid] = f"{ns}/{roles[k % len(roles)]}_{k:03d}"
                members.append(nid)
            self.ns_nodes[ns] = members

    def remaining(self) -> int:
        return self.edge_budget - len(self.edges)

    def add_topic(self, name: str, pubs: list[str], subs: list[str]) -> bool:
        """Add a topic if it adds at least one new edge, truncating subs to fit the budget."""
        pubs = sorted(set(pubs))
        subs = sorted(set(subs) - set(pubs))
        if not pubs or not subs or self.remaining() <= 0:
            return False
        while len(pubs) * len(subs) > self.remaining():
            if len(subs) > self.remaining() and len(pubs) > 1:
                pubs = pubs[:-1]
            elif len(pubs) * (len(subs) - 1) >= self.remaining() or len(pubs) == 1:
                subs = subs[:-1]
            else:
                pubs = pubs[:-1]
            if not pubs or not subs:
                return False
        topic_id = f"topic-{len(self.topics):04d}"
        type_name = _TYPES[self.rng.randrange(len(_TYPES))]
        for p in pubs:
            for s in subs:
                self.edges.add((p, s, topic_id))
        self.topics.append((name, type_name, pubs, subs))
        return True

    def pick(self, ns: str, count: int, exclude: set[str] | None = None) -> list[str]:
        pool = [n for n in self.ns_nodes[ns] if n not in self.isolated and n not in (exclude or ())]
        return self.rng.sample(pool, min(count, len(pool)))

    def build(self) -> None:
        rng = self.rng
        # 1. Feedback cycles: a ring of dedicated topics (each node publishes to the next).
        for c, (ns, size) in enumerate(_CYCLES):
            ring = self.pick(ns, size)
            for i, node in enumerate(ring):
                self.add_topic(f"{ns}/loop_{c}/stage_{i}", [node], [ring[(i + 1) % len(ring)]])
        # 2. Global fan-out / fan-in topics.
        self.add_topic("/clock", self.pick("/tools", 1), self.rng.sample(self.active, 60))
        self.add_topic("/tf", self.pick("/robot1", 2) + self.pick("/robot2", 2), self.active[:40])
        self.add_topic("/diagnostics_agg", self.rng.sample(self.active, 40), self.pick("/tools", 1))
        self.add_topic("/sensors/lidar/scan", self.pick("/sensors", 1), self.pick("/nav", 6))
        # 3. Coverage: every non-isolated node joins at least one topic.
        covered = {n for p, s, _ in self.edges for n in (p, s)}
        for node in self.active:
            if node in covered or self.remaining() <= 0:
                continue
            partner = rng.choice([n for n in self.ns_nodes[self.node_ns[node]] if n != node])
            ns = self.node_ns[node]
            if partner in self.isolated:
                continue
            idx = len(self.topics)
            if rng.random() < 0.5:
                self.add_topic(f"{ns}/state_{idx}", [node], [partner])
            else:
                self.add_topic(f"{ns}/state_{idx}", [partner], [node])
        # 4. Random topics, mostly intra-namespace, until the budget is met exactly.
        names = [ns for ns, _, _ in _NAMESPACES]
        weights = [share for _, share, _ in _NAMESPACES]
        while self.remaining() > 0:
            ns = rng.choices(names, weights)[0]
            pubs = self.pick(ns, rng.choice([1, 1, 1, 2, 3]))
            n_subs = rng.choice([1, 1, 2, 2, 3, 4, 6, 8])
            subs: list[str] = []
            for _ in range(n_subs):
                home = ns if rng.random() < 0.7 else rng.choice(names)
                subs.extend(self.pick(home, 1))
            self.add_topic(f"{ns}/data_{len(self.topics)}", pubs, subs)


def build_reference_graph(
    seed: int = DEFAULT_SEED, nodes: int = DEFAULT_NODES, edges: int = DEFAULT_EDGES
) -> SystemModel:
    """Build the deterministic synthetic benchmark graph with exactly ``nodes``/``edges``."""
    if nodes < 50 or edges < 1:
        raise ValueError("reference graph needs at least 50 nodes and 1 edge")
    b = _Builder(random.Random(seed), nodes, edges)  # noqa: S311  (deterministic, not crypto)
    b.build()

    t = REFERENCE_EPOCH
    target = Target(
        id=TARGET_ID,
        label="Synthetic benchmark graph (recorded)",
        kind="recorded",
        environment="recorded",
        capabilities=["inspect", "replay_readonly"],
        environment_id=ENV_ID,
        agent_compatibility="not_required",
    )
    environment = ExecutionEnvironment(
        id=ENV_ID,
        target_id=TARGET_ID,
        kind="recorded",
        identity_hint=f"synthetic-benchmark-seed-{seed}",
        distro="jazzy",
        rmw="rmw_fastrtps_cpp",
        capabilities=["passive_inspect"],
    )
    context = DomainContext(
        id=CONTEXT_ID,
        target_id=TARGET_ID,
        domain_id=BENCHMARK_DOMAIN_ID,
        distro="jazzy",
        rmw="rmw_fastrtps_cpp",
        collector_id=ORIGIN,
        environment_id=ENV_ID,
    )
    runtime = {
        nid: RuntimeInstance(
            id=nid,
            context_id=CONTEXT_ID,
            target_id=TARGET_ID,
            fqn=b.fqns[nid],
            presence="recorded",
            first_seen=t,
            last_seen=t,
            evidence=[
                Evidence(
                    kind="synthetic_record",
                    detail="Synthetic benchmark node.",
                    observed_at=t,
                    origin=ORIGIN,
                )
            ],
        )
        for nid in b.node_ids
    }

    interfaces: dict[str, InterfaceVariant] = {}
    for i, type_name in enumerate(_TYPES):
        iid = f"iface-{i:02d}"
        interfaces[iid] = InterfaceVariant(
            id=iid,
            declared_name=type_name,
            type_hash=f"RIHS01_synthetic_{i:02d}",
            definition_ref=type_name,
            resolution="resolved",
        )
    type_to_iface = {name: f"iface-{i:02d}" for i, name in enumerate(_TYPES)}

    # Interface-variant conflicts: the last subscriber of the first topics with >= 2 subscribers
    # sees a second, differently hashed variant of the same declared type.
    conflict_topics = [i for i, (_, _, _, subs) in enumerate(b.topics) if len(subs) >= 2][
        :_CONFLICT_TOPICS
    ]
    conflict_subscriber: dict[int, str] = {}
    for ti in conflict_topics:
        name, type_name, _, subs = b.topics[ti]
        base = interfaces[type_to_iface[type_name]]
        alt_id = f"iface-conflict-{ti:04d}"
        interfaces[base.id] = base.model_copy(update={"resolution": "conflicting"})
        interfaces[alt_id] = InterfaceVariant(
            id=alt_id,
            declared_name=type_name,
            type_hash=f"RIHS01_synthetic_conflict_{ti:04d}",
            definition_ref=f"{type_name}@conflict",
            resolution="conflicting",
        )
        conflict_subscriber[ti] = subs[-1]

    endpoints: dict[str, Endpoint] = {}
    topics: dict[str, Topic] = {}
    for ti, (name, type_name, pubs, subs) in enumerate(b.topics):
        topic_id = f"topic-{ti:04d}"
        iface_ids = [type_to_iface[type_name]]
        ep_ids: list[str] = []
        for kind, members in (("publisher", pubs), ("subscriber", subs)):
            for nid in members:
                iface = type_to_iface[type_name]
                if (
                    ti in conflict_subscriber
                    and kind == "subscriber"
                    and nid == (conflict_subscriber[ti])
                ):
                    iface = f"iface-conflict-{ti:04d}"
                    iface_ids.append(iface)
                eid = f"ep-{ti:04d}-{kind[:3]}-{nid[3:]}"
                endpoints[eid] = Endpoint(
                    id=eid,
                    context_id=CONTEXT_ID,
                    runtime_id=nid,
                    kind=kind,
                    topic_id=topic_id,
                    interface_id=iface,
                    qos={"reliability": "reliable", "durability": "volatile"},
                )
                ep_ids.append(eid)
        topics[topic_id] = Topic(
            id=topic_id,
            context_id=CONTEXT_ID,
            name=name,
            interface_ids=sorted(iface_ids),
            endpoint_ids=ep_ids,
            rate_hz=float(10 * (1 + ti % 10)),
            rate_state="recorded",
        )

    model = SystemModel(
        sequence=0,
        t=t,
        targets={target.id: target},
        environments={environment.id: environment},
        contexts={context.id: context},
        runtime=runtime,
        interfaces=dict(sorted(interfaces.items())),
        endpoints=dict(sorted(endpoints.items())),
        topics=topics,
    )
    errors = model.validate_references()
    if errors:
        raise ValueError("Reference graph failed validation: " + "; ".join(errors))
    return model


def project_node_graph(model: SystemModel) -> tuple[list[str], list[tuple[str, str, str]]]:
    """Project ``model`` to ``(node ids, (publisher, subscriber, topic id) edges)``."""
    nodes = sorted(model.runtime)
    pubs: dict[str, set[str]] = {}
    subs: dict[str, set[str]] = {}
    for ep in model.endpoints.values():
        if ep.runtime_id is None or ep.topic_id is None:
            continue
        if ep.kind == "publisher":
            pubs.setdefault(ep.topic_id, set()).add(ep.runtime_id)
        elif ep.kind == "subscriber":
            subs.setdefault(ep.topic_id, set()).add(ep.runtime_id)
    edges = {
        (p, s, topic_id)
        for topic_id, publishers in pubs.items()
        for p in publishers
        for s in subs.get(topic_id, ())
        if p != s
    }
    return nodes, sorted(edges)


def model_digest(model: SystemModel) -> str:
    """sha256 over canonical JSON (sorted keys, compact separators) of the model."""
    payload = json.dumps(model.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def describe(
    seed: int = DEFAULT_SEED, nodes: int = DEFAULT_NODES, edges: int = DEFAULT_EDGES
) -> dict[str, Any]:
    """Build the graph and return the values frozen in ``benchmark_inputs.json``."""
    model = build_reference_graph(seed, nodes, edges)
    n, e = project_node_graph(model)
    return {
        "seed": seed,
        "node_count": len(n),
        "edge_count": len(e),
        "sha256": model_digest(model),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Reference benchmark graph (P0-15, E03).")
    parser.add_argument("--seed", type=int, default=None)
    parser.add_argument("--check", type=Path, help="Compare against a benchmark_inputs.json file.")
    args = parser.parse_args(argv)

    frozen: dict[str, Any] | None = None
    seed = args.seed if args.seed is not None else DEFAULT_SEED
    if args.check is not None:
        frozen = json.loads(args.check.read_text(encoding="utf-8"))["fixtures"][FIXTURE_ID]
        if args.seed is None:
            seed = int(frozen["seed"])
    got = describe(seed)
    print(json.dumps(got, sort_keys=True))
    if frozen is not None:
        want = {k: frozen[k] for k in got}
        if got != want:
            print(f"MISMATCH: frozen {json.dumps(want, sort_keys=True)}", file=sys.stderr)
            return 1
        print("OK: matches frozen inputs")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
