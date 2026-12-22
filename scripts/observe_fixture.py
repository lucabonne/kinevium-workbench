#!/usr/bin/env python3
"""Launch ``mixed_robot_ws`` and check its deliberate faults with the ``ros2`` CLI (P0-03).

Run with the ROS environment and the fixture's ``install/setup.bash`` sourced::

    python3 scripts/observe_fixture.py --output fixture-observations.json

Two launches are made one after the other, both with localhost-only discovery:

1. ``faults_scenario.launch.py`` (includes ``robot.launch.py`` with faults and the
   component container) on ``--domain-id``;
2. the ``multi_domain_same_fqn`` trigger from ``expected_observations.yaml``, whose
   nodes pin themselves to the declared domains, which are then listed one by one.

Exit status is non-zero if a declared fault is not observed, an expected node or
topic is missing, or a process other than the declared one dies. Collection (I/O)
and evaluation (pure, unit tested without ROS) are kept separate.

Assumed Humble/Jazzy CLI output formats (parsing ignores anything else):

``ros2 node list``: one fully qualified name per line, repeated for duplicates.
A duplicate-name ``WARNING:`` line may also appear.

``ros2 topic list -t``: ``/topic [pkg/msg/A]`` or ``/topic [pkg/msg/A, pkg/msg/B]``.

``ros2 topic info -v <topic>`` (Jazzy adds ``Topic type hash:``)::

    Type: std_msgs/msg/String           (a Python list when several types)

    Publisher count: 1

    Node name: driver_node
    Node namespace: /
    Topic type: std_msgs/msg/String
    Endpoint type: PUBLISHER
    GID: 01.0f...
    QoS profile:
      Reliability: RELIABLE
      ...

    Subscription count: 0

``ros2 topic echo`` of ``tf2_msgs/msg/TFMessage``: YAML documents separated by ``---``
with ``transforms[].header.frame_id`` and ``transforms[].child_frame_id``.

``ros2 launch`` on a process exit::

    [ERROR] [name-N]: process has died [pid P, exit code C, cmd '... -r __node:=x ...'].
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_EXPECTED = REPO_ROOT / "examples" / "mixed_robot_ws" / "expected_observations.yaml"
# Same domain as the ros_environment entries in tests/benchmark/benchmark_inputs.json.
DEFAULT_DOMAIN_ID = 77
PACKAGE = "mixed_robot_bringup"
TOP_LAUNCH = "faults_scenario.launch.py"

SPIN_TIME_S = 4
CLI_TIMEOUT_S = 20.0
RETRY_BUDGET_S = 150.0  # no further retries after this, so a broken run still ends in time
UNKNOWN_NODE = "_NODE_NAME_UNKNOWN_"
ROOT_FRAME = "base_link"
# Declared faults the ros2 CLI cannot show at all (id -> reason). Currently none.
UNOBSERVABLE_WITH_CLI: dict[str, str] = {}

_DIED_RE = re.compile(r"process has died \[pid \d+, exit code (-?\d+), cmd '(.*)'\]")

Expected = dict[str, Any]


@dataclass
class Observations:
    """Raw CLI text, exactly as collected."""

    nodes_early: str = ""  # before the declared exit
    nodes_late: str = ""  # after it
    topics: str = ""
    topic_info: dict[str, str] = field(default_factory=dict)
    tf: str = ""  # concatenated /tf_static (and /tf) echo output
    launch_log: list[tuple[float, str]] = field(default_factory=list)  # (seconds, line)
    domain_nodes: dict[int, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Endpoint:
    node: str
    kind: str  # PUBLISHER or SUBSCRIPTION
    type: str
    reliability: str


@dataclass(frozen=True)
class TopicInfo:
    publisher_count: int
    endpoints: tuple[Endpoint, ...]

    def publishers(self) -> list[Endpoint]:
        return [e for e in self.endpoints if e.kind == "PUBLISHER"]

    def subscribers(self) -> list[Endpoint]:
        return [e for e in self.endpoints if e.kind == "SUBSCRIPTION"]


# --- parsing -----------------------------------------------------------------


def lifecycle_configured(text: str) -> bool:
    """True once ``ros2 lifecycle set <node> configure`` has taken effect.

    ros2lifecycle prints ``Transitioning successful``; when the node is already past
    ``unconfigured`` (an earlier attempt succeeded), ``configure`` is no longer offered
    and it prints ``Unknown transition requested``. ``Node not found`` means the CLI
    missed discovery, so the caller retries.
    """
    return "Transitioning successful" in text or "Unknown transition requested" in text


def parse_node_list(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines() if line.strip().startswith("/")]


def parse_topic_list(text: str) -> dict[str, list[str]]:
    topics: dict[str, list[str]] = {}
    for line in text.splitlines():
        match = re.match(r"\s*(/\S*)\s*(?:\[(.*)\])?\s*$", line)
        if match:
            types = (match.group(2) or "").split(",")
            topics[match.group(1)] = [t.strip() for t in types if t.strip()]
    return topics


def parse_topic_info(text: str) -> TopicInfo | None:
    """Return ``None`` when the output is not a topic description (e.g. unknown topic)."""
    count = re.search(r"^Publisher count:\s*(\d+)", text, re.MULTILINE)
    if count is None:
        return None
    endpoints = []
    for block in re.split(r"(?m)^(?=Node name:)", text):
        if not block.startswith("Node name:"):
            continue
        fields: dict[str, str] = {}
        for line in block.splitlines():
            key, sep, value = line.strip().partition(":")
            if sep:
                fields.setdefault(key, value.strip())
        name = fields.get("Node name", "")
        namespace = fields.get("Node namespace", "/").rstrip("/")
        reliability = fields.get("Reliability", "").upper()
        for policy in ("BEST_EFFORT", "RELIABLE"):
            if policy in reliability:
                reliability = policy
        endpoints.append(
            Endpoint(
                node=name if name == UNKNOWN_NODE else f"{namespace}/{name}",
                kind=fields.get("Endpoint type", "").rsplit(".", 1)[-1].upper(),
                type=fields.get("Topic type", ""),
                reliability=reliability,
            )
        )
    return TopicInfo(int(count.group(1)), tuple(endpoints))


def parse_tf_edges(text: str) -> set[tuple[str, str]]:
    """``(parent, child)`` frame pairs; unparsable (e.g. cut off) documents are skipped."""
    edges: set[tuple[str, str]] = set()
    for chunk in re.split(r"(?m)^---\s*$", text):
        try:
            message = yaml.safe_load(chunk)
        except yaml.YAMLError:
            continue
        if not isinstance(message, dict):
            continue
        for transform in message.get("transforms") or []:
            try:
                parent = str(transform["header"]["frame_id"])
                child = str(transform["child_frame_id"])
            except (KeyError, TypeError):
                continue
            edges.add((parent.lstrip("/"), child.lstrip("/")))
    return edges


def connected_frames(edges: set[tuple[str, str]], start: str) -> set[str]:
    seen = {start}
    while True:
        grown = seen | {b for a, b in edges if a in seen} | {a for a, b in edges if b in seen}
        if grown == seen:
            return seen
        seen = grown


def process_exits(log: Sequence[tuple[float, str]]) -> list[tuple[float, int, str]]:
    """``(seconds, exit_code, cmd)`` for every ``process has died`` launch line."""
    exits = []
    for elapsed, line in log:
        match = _DIED_RE.search(line)
        if match:
            exits.append((elapsed, int(match.group(1)), match.group(2)))
    return exits


def _is_node(cmd: str, fqn: str) -> bool:
    name = re.escape(fqn.rsplit("/", 1)[-1])
    return re.search(rf"__node:={name}(?![A-Za-z0-9_])", cmd) is not None


# --- fault checks ------------------------------------------------------------

Verdict = tuple[bool, list[str]]


def _info(obs: Observations, topic: str) -> TopicInfo:
    return parse_topic_info(obs.topic_info.get(topic, "")) or TopicInfo(0, ())


def _describe(topic: str, info: TopicInfo) -> list[str]:
    lines = [f"{topic}: publisher count {info.publisher_count}"]
    lines += [f"{topic}: {e.kind} {e.node} {e.type} {e.reliability}" for e in info.endpoints]
    return lines


def _check_qos(subjects: Expected, obs: Observations) -> Verdict:
    info = _info(obs, subjects["topic"])
    offered = str(subjects["offered_reliability"]).upper()
    requested = str(subjects["requested_reliability"]).upper()
    ok = any(
        e.node == subjects["publisher_node"] and e.reliability == offered for e in info.publishers()
    ) and any(
        e.node == subjects["subscriber_node"] and e.reliability == requested
        for e in info.subscribers()
    )
    return ok, _describe(subjects["topic"], info)


def _check_type_mismatch(subjects: Expected, obs: Observations) -> Verdict:
    topic = subjects["topic"]
    info = _info(obs, topic)
    listed = parse_topic_list(obs.topics).get(topic, [])
    wanted = subjects["publishers"]
    found = {(e.node, e.type) for e in info.publishers()}
    ok = all((p["node"], p["type"]) in found and p["type"] in listed for p in wanted)
    ok = ok and len({p["type"] for p in wanted}) > 1
    return ok, [f"ros2 topic list -t: {topic} {listed}", *_describe(topic, info)]


def _check_declared_not_live(subjects: Expected, obs: Observations) -> Verdict:
    node, declared = subjects["node"], subjects["declared_topic"]
    remapped = subjects["remapped_topic"]
    declared_info = parse_topic_info(obs.topic_info.get(declared, ""))
    remapped_info = _info(obs, remapped)
    alive = node in parse_node_list(obs.nodes_early)
    ok = (
        alive
        and declared_info is not None
        and not any(e.node in (node, UNKNOWN_NODE) for e in declared_info.publishers())
        and any(e.node == node for e in remapped_info.publishers())
    )
    evidence = [f"{node} in node list: {alive}"]
    evidence += _describe(declared, declared_info or TopicInfo(0, ()))
    return ok, evidence + _describe(remapped, remapped_info)


def _check_node_exit(subjects: Expected, obs: Observations) -> Verdict:
    node = subjects["node"]
    code, after = int(subjects["exit_code"]), float(subjects["exit_after_s"])
    exits = [(t, c) for t, c, cmd in process_exits(obs.launch_log) if _is_node(cmd, node)]
    was_alive = node in parse_node_list(obs.nodes_early)
    late = parse_node_list(obs.nodes_late)
    gone = bool(late) and node not in late
    # The timer starts after process start-up, so the exit is never early.
    timely = any(c == code and after - 1.0 <= t <= after + 30.0 for t, c in exits)
    evidence = [f"{node} listed before exit: {was_alive}", f"{node} absent afterwards: {gone}"]
    evidence += [f"launch: exit code {c} at {t:.1f}s after launch" for t, c in exits]
    return was_alive and gone and timely, evidence


def _check_tf_orphan(subjects: Expected, obs: Observations) -> Verdict:
    parent, child = subjects["parent_frame"], subjects["child_frame"]
    edges = parse_tf_edges(obs.tf)
    island = connected_frames(edges, child)
    ok = (parent, child) in edges and ROOT_FRAME not in island
    evidence = [f"tf edge {a} -> {b}" for a, b in sorted(edges)]
    return ok, [*evidence, f"frames connected to {child}: {sorted(island)}"]


def _check_duplicate(subjects: Expected, obs: Observations) -> Verdict:
    fqn = subjects["fqn"]
    count = parse_node_list(obs.nodes_early).count(fqn)
    wanted = len(subjects["instances"])
    return count >= wanted, [f"ros2 node list shows {fqn} {count} time(s), expected {wanted}"]


def _check_multi_domain(subjects: Expected, obs: Observations) -> Verdict:
    fqn = subjects["fqn"]
    evidence, ok = [], True
    for domain in subjects["domains"]:
        count = parse_node_list(obs.domain_nodes.get(int(domain), "")).count(fqn)
        evidence.append(f"ROS_DOMAIN_ID={domain}: {fqn} listed {count} time(s)")
        ok = ok and count == 1
    return ok, evidence


CHECKS: dict[str, Callable[[Expected, Observations], Verdict]] = {
    "qos_incompatible": _check_qos,
    "type_mismatch": _check_type_mismatch,
    "declared_not_live": _check_declared_not_live,
    "node_exit_after_30s": _check_node_exit,
    "tf_orphan": _check_tf_orphan,
    "duplicate_node_name": _check_duplicate,
    "multi_domain_same_fqn": _check_multi_domain,
}


def check_fault(fault: Expected, obs: Observations) -> Verdict:
    check = CHECKS.get(fault["id"])
    if check is None:
        return False, ["no CLI check implemented for this declared fault"]
    return check(fault["subjects"], obs)


def missing_inventory(expected: Expected, obs: Observations) -> tuple[list[str], list[str]]:
    nodes = set(parse_node_list(obs.nodes_early))
    topics = parse_topic_list(obs.topics)
    missing_nodes = [n["fqn"] for n in expected["nodes"] if n["fqn"] not in nodes]
    missing_topics = [
        f"{t['name']} [{t['type']}]"
        for t in expected["topics"]
        if t["type"] not in topics.get(t["name"], [])
    ]
    return missing_nodes, missing_topics


def evaluate(expected: Expected, obs: Observations) -> dict[str, Any]:
    """Compare observations with ``expected_observations.yaml``; no ROS needed."""
    faults: dict[str, Any] = {}
    for fault in expected["faults"]:
        fault_id = fault["id"]
        if fault_id in UNOBSERVABLE_WITH_CLI:
            faults[fault_id] = {
                "observed": "unobservable_with_cli",
                "evidence": [UNOBSERVABLE_WITH_CLI[fault_id]],
            }
            continue
        observed, evidence = check_fault(fault, obs)
        faults[fault_id] = {"observed": observed, "evidence": evidence}

    missing_nodes, missing_topics = missing_inventory(expected, obs)
    exit_nodes = [
        f["subjects"]["node"] for f in expected["faults"] if "exit_code" in f.get("subjects", {})
    ]
    unexpected = [
        f"exit code {code}: {cmd}"
        for _, code, cmd in process_exits(obs.launch_log)
        if not any(_is_node(cmd, node) for node in exit_nodes)
    ]
    failed = sorted(k for k, v in faults.items() if v["observed"] is False)
    return {
        "schema_version": 1,
        "ok": not (failed or missing_nodes or missing_topics or unexpected),
        "faults": faults,
        "failed_faults": failed,
        "missing_nodes": missing_nodes,
        "missing_topics": missing_topics,
        "unexpected_exits": unexpected,
        "inventory": {
            "nodes": sorted(Counter(parse_node_list(obs.nodes_early)).elements()),
            "topics": parse_topic_list(obs.topics),
            "domains": {str(d): parse_node_list(t) for d, t in sorted(obs.domain_nodes.items())},
        },
    }


# --- collection (needs ROS) --------------------------------------------------


def ros_env(domain_id: int) -> dict[str, str]:
    env = dict(os.environ)
    env["ROS_DOMAIN_ID"] = str(domain_id)
    env.setdefault("RMW_IMPLEMENTATION", "rmw_fastrtps_cpp")
    env["PYTHONUNBUFFERED"] = "1"
    env["RCUTILS_LOGGING_BUFFERED_STREAM"] = "0"
    env.pop("ROS_LOCALHOST_ONLY", None)
    env.pop("ROS_AUTOMATIC_DISCOVERY_RANGE", None)
    if env.get("ROS_DISTRO") == "humble":
        env["ROS_LOCALHOST_ONLY"] = "1"
    else:
        env["ROS_AUTOMATIC_DISCOVERY_RANGE"] = "LOCALHOST"
    return env


def _signal_group(proc: subprocess.Popen[str], sig: signal.Signals) -> None:
    with contextlib.suppress(ProcessLookupError):
        os.killpg(proc.pid, sig)


def run_cli(args: Sequence[str], domain_id: int, timeout: float = CLI_TIMEOUT_S) -> str:
    """Run ``ros2 <args>`` and return combined output, also echoing it to the log."""
    ros2 = shutil.which("ros2") or "ros2"
    proc = subprocess.Popen(  # noqa: S603 - fixed argv, no shell
        [ros2, *args],
        env=ros_env(domain_id),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
        start_new_session=True,
    )
    note = ""
    try:
        out, _ = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        _signal_group(proc, signal.SIGKILL)
        out, _ = proc.communicate()
        note = f" (timed out after {timeout:.0f}s)"
    finally:
        _signal_group(proc, signal.SIGKILL)
    print(f"--- [domain {domain_id}] ros2 {' '.join(args)} -> rc={proc.returncode}{note}")
    print(out.rstrip(), flush=True)
    return out


class Launch:
    """``ros2 launch`` in its own process group, with timestamped output."""

    def __init__(self, args: Sequence[str], domain_id: int) -> None:
        self.args = ["launch", PACKAGE, *args]
        self.domain_id = domain_id
        self.log: list[tuple[float, str]] = []

    def __enter__(self) -> Launch:
        ros2 = shutil.which("ros2") or "ros2"
        print(f"=== [domain {self.domain_id}] ros2 {' '.join(self.args)}", flush=True)
        self.started = time.monotonic()
        self.proc = subprocess.Popen(  # noqa: S603 - fixed argv, no shell
            [ros2, *self.args],
            env=ros_env(self.domain_id),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
            start_new_session=True,
        )
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()
        return self

    def _read(self) -> None:
        for line in self.proc.stdout or ():
            self.log.append((time.monotonic() - self.started, line.rstrip("\n")))

    def snapshot(self) -> list[tuple[float, str]]:
        return list(self.log)

    def __exit__(self, *exc: object) -> None:
        try:
            for sig, wait in ((signal.SIGINT, 15.0), (signal.SIGTERM, 5.0)):
                _signal_group(self.proc, sig)
                try:
                    self.proc.wait(timeout=wait)
                    break
                except subprocess.TimeoutExpired:
                    continue
        finally:
            _signal_group(self.proc, signal.SIGKILL)  # stragglers in the group
            self.proc.wait(timeout=10)
            self.reader.join(timeout=5)
            print(f"=== launch output ({' '.join(self.args)})")
            for elapsed, line in self.snapshot():
                print(f"{elapsed:7.2f} {line}")
            print("=== end of launch output", flush=True)


class Collector:
    def __init__(self, expected: Expected, domain_id: int) -> None:
        self.expected = expected
        self.domain_id = domain_id
        self.obs = Observations()
        self.faults = {f["id"]: f for f in expected["faults"]}
        self.retry_until = time.monotonic() + RETRY_BUDGET_S

    def _retry(self, collect: Callable[[], None], done: Callable[[], bool]) -> None:
        for attempt in range(4):
            if attempt:
                if time.monotonic() > self.retry_until:
                    return
                time.sleep(1.0)
            collect()
            if done():
                return

    def _fault_seen(self, fault_id: str) -> bool:
        fault = self.faults.get(fault_id)
        return fault is None or check_fault(fault, self.obs)[0]

    def _daemonless(self, *verb: str, extra: Sequence[str] = ()) -> str:
        return run_cli(
            [*verb, "--no-daemon", "--spin-time", str(SPIN_TIME_S), *extra], self.domain_id
        )

    def _nodes(self) -> str:
        return self._daemonless("node", "list")

    def _topic_info(self, topic: str) -> None:
        self.obs.topic_info[topic] = self._daemonless("topic", "info", extra=["-v", topic])

    def main_scenario(self) -> None:
        subjects = {k: v["subjects"] for k, v in self.faults.items()}
        exit_after = float(subjects["node_exit_after_30s"]["exit_after_s"])
        transient = subjects["node_exit_after_30s"]["node"]
        wanted_nodes = {n["fqn"] for n in self.expected["nodes"]} | {transient}

        with Launch([TOP_LAUNCH, f"exit_after_s:={exit_after}"], self.domain_id) as launch:
            try:
                # First, and repeated, because it must happen before the transient node exits.
                def early() -> None:
                    text = self._nodes()
                    # Keep the best sample: a retry after the exit must not lose the node.
                    old = parse_node_list(self.obs.nodes_early)
                    new = parse_node_list(text)
                    if len(wanted_nodes & set(new)) >= len(wanted_nodes & set(old)):
                        self.obs.nodes_early = text

                time.sleep(3.0)
                self._retry(
                    early,
                    lambda: (
                        wanted_nodes <= set(parse_node_list(self.obs.nodes_early))
                        and self._fault_seen("duplicate_node_name")
                    ),
                )

                def topics() -> None:
                    self.obs.topics = self._daemonless("topic", "list", extra=["-t"])

                mismatch = subjects["type_mismatch"]["topic"]

                def mismatch_both() -> None:
                    topics()
                    self._topic_info(mismatch)

                self._retry(mismatch_both, lambda: self._fault_seen("type_mismatch"))
                qos = subjects["qos_incompatible"]["topic"]
                self._retry(
                    lambda: self._topic_info(qos), lambda: self._fault_seen("qos_incompatible")
                )
                not_live = subjects["declared_not_live"]

                def declared() -> None:
                    self._topic_info(not_live["declared_topic"])
                    self._topic_info(not_live["remapped_topic"])

                self._retry(declared, lambda: self._fault_seen("declared_not_live"))
                self._retry(self._tf, lambda: self._fault_seen("tf_orphan"))
                self._configure_lifecycle_nodes()
                self._retry(topics, lambda: not missing_inventory(self.expected, self.obs)[1])

                deadline = launch.started + exit_after + 30.0
                while time.monotonic() < deadline and not any(
                    _is_node(cmd, transient) for _, _, cmd in process_exits(launch.snapshot())
                ):
                    time.sleep(0.5)
                self.obs.launch_log = launch.snapshot()

                def late() -> None:
                    self.obs.nodes_late = self._nodes()

                self._retry(late, lambda: self._fault_seen("node_exit_after_30s"))
            finally:
                # Snapshot before teardown so shutdown exits are not counted.
                self.obs.launch_log = launch.snapshot()

    def _tf(self) -> None:
        topics = parse_topic_list(self.obs.topics)
        echo = ["--once", "--qos-reliability", "reliable"]
        text = run_cli(
            ["topic", "echo", "/tf_static", "tf2_msgs/msg/TFMessage", *echo]
            + ["--qos-durability", "transient_local"],
            self.domain_id,
        )
        if "/tf" in topics:
            text += "\n---\n" + run_cli(
                ["topic", "echo", "/tf", "tf2_msgs/msg/TFMessage", "--once"], self.domain_id, 8.0
            )
        self.obs.tf = text

    def _configure_lifecycle_nodes(self) -> None:
        """Managed publishers only exist once their lifecycle node is configured."""
        for node in self.expected["nodes"]:
            if not any(p.get("managed") for p in node.get("publishers", [])):
                continue
            # A short-lived CLI can miss discovery and print "Node not found": retry.
            self._configure_one(node["fqn"])

    def _configure_one(self, fqn: str) -> None:
        last = [""]

        def configure() -> None:
            last[0] = self._daemonless("lifecycle", "set", extra=[fqn, "configure"])

        self._retry(configure, lambda: lifecycle_configured(last[0]))

    def multi_domain_scenario(self) -> None:
        fault = self.faults.get("multi_domain_same_fqn")
        if fault is None:
            return
        trigger = fault["trigger"]
        args = [trigger["launch_file"], *str(trigger["args"]).split()]
        domains = [int(d) for d in fault["subjects"]["domains"]]
        with Launch(args, self.domain_id):
            time.sleep(3.0)
            for domain in domains:

                def listing(domain: int = domain) -> None:
                    self.obs.domain_nodes[domain] = run_cli(
                        ["node", "list", "--no-daemon", "--spin-time", str(SPIN_TIME_S)], domain
                    )

                def seen(domain: int = domain) -> bool:
                    text = self.obs.domain_nodes.get(domain, "")
                    return fault["subjects"]["fqn"] in parse_node_list(text)

                self._retry(listing, seen)


def _terminate(signum: int, frame: object) -> None:
    raise KeyboardInterrupt  # unwind so that launches are torn down


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n", 1)[0])
    parser.add_argument("--expected", type=Path, default=DEFAULT_EXPECTED)
    parser.add_argument("--output", type=Path, default=Path("fixture-observations.json"))
    parser.add_argument("--domain-id", type=int, default=DEFAULT_DOMAIN_ID)
    args = parser.parse_args(argv)

    expected = yaml.safe_load(args.expected.read_text(encoding="utf-8"))
    signal.signal(signal.SIGTERM, _terminate)
    collector = Collector(expected, args.domain_id)
    started = time.monotonic()
    errors = []
    for scenario in (collector.main_scenario, collector.multi_domain_scenario):
        try:
            scenario()
        except (OSError, subprocess.SubprocessError, KeyError, ValueError) as exc:
            errors.append(f"{scenario.__name__}: {type(exc).__name__}: {exc}")

    report = evaluate(expected, collector.obs)
    report["errors"] = errors
    report["ok"] = report["ok"] and not errors
    report["ros_distro"] = os.environ.get("ROS_DISTRO", "")
    report["domain_id"] = args.domain_id
    report["duration_s"] = round(time.monotonic() - started, 1)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    print("=== fixture observation summary")
    for fault_id, verdict in report["faults"].items():
        print(f"{fault_id}: observed={verdict['observed']}")
        for line in verdict["evidence"]:
            print(f"    {line}")
    for key in ("missing_nodes", "missing_topics", "unexpected_exits", "errors"):
        print(f"{key}: {report[key]}")
    print(f"ok={report['ok']} in {report['duration_s']}s; report: {args.output}")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
