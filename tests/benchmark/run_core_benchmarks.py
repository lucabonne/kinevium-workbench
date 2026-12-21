"""Core-only smoke benchmarks for P0-15 / E03 (no UI, no ROS install).

Measures what is measurable now: building the reference graph, serialising the snapshot,
applying a stream of valid deltas through the D70 ``StreamTracker`` and the node-graph
projection. Warm-up and repetition counts come from ``benchmark_inputs.json``.

The result is evidence-shaped JSON (design §22.5). Unless ``--reference`` is given on
dedicated reference hardware the status is ``harness_smoke`` and the numbers are NOT
performance claims. This script never writes into ``reference_benchmarks.json``.

Usage::

    python tests/benchmark/run_core_benchmarks.py [--quick] [--reference] [--output PATH]
"""

from __future__ import annotations

import argparse
import json
import math
import os
import platform
import statistics
import subprocess  # noqa: S404  (fixed git argv, no shell)
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[1]
INPUTS_PATH = HERE / "benchmark_inputs.json"
sys.path.insert(0, str(REPO_ROOT / "core" / "kinevium_core"))

from kinevium_core.benchmark.synthetic_graph import (  # noqa: E402
    build_reference_graph,
    project_node_graph,
)
from kinevium_core.protocol.messages import (  # noqa: E402
    DeltaMessage,
    DeltaOp,
    SnapshotMessage,
    StreamTracker,
)

QUICK_WARM_UP = 1
QUICK_REPETITIONS = 3


def summarise(samples_ms: list[float]) -> dict[str, float | int]:
    """Median, 95th percentile (nearest rank) and worst observation."""
    ordered = sorted(samples_ms)
    rank = max(1, math.ceil(0.95 * len(ordered)))
    return {
        "n": len(ordered),
        "median": statistics.median(ordered),
        "p95": ordered[rank - 1],
        "worst": ordered[-1],
    }


def measure(fn: Callable[[], Any], warm_up: int, repetitions: int) -> tuple[list[float], Any]:
    result: Any = None
    for _ in range(warm_up):
        result = fn()
    samples: list[float] = []
    for _ in range(repetitions):
        start = time.perf_counter()
        result = fn()
        samples.append((time.perf_counter() - start) * 1000.0)
    return samples, result


def _git_commit() -> str | None:
    try:
        proc = subprocess.run(  # noqa: S603
            ["git", "rev-parse", "HEAD"],  # noqa: S607
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return proc.stdout.strip() if proc.returncode == 0 and proc.stdout.strip() else None


def _environment() -> dict[str, Any]:
    return {
        "os": platform.platform(),
        "kernel": platform.release(),
        "machine": platform.machine(),
        "processor": platform.processor() or None,
        "cpu_count": os.cpu_count(),
        "python_version": platform.python_version(),
        "python_implementation": platform.python_implementation(),
    }


def _delta_stream(snapshot: SnapshotMessage, count: int) -> list[DeltaMessage]:
    """Valid sequenced deltas toggling the rate of one existing topic."""
    topic = snapshot.model.topics["topic-0000"]
    out = []
    for i in range(1, count + 1):
        value = topic.model_copy(update={"rate_hz": 10.0 + (i % 7)}).model_dump(mode="json")
        out.append(
            DeltaMessage(
                stream_id=snapshot.stream_id,
                seq=snapshot.seq + i,
                prev_seq=snapshot.seq + i - 1,
                t=snapshot.model.t + i,
                ops=[DeltaOp(op="set", collection="topics", key=topic.id, value=value)],
            )
        )
    return out


def run(quick: bool = False, reference: bool = False) -> dict[str, Any]:
    inputs = json.loads(INPUTS_PATH.read_text(encoding="utf-8"))
    rep = inputs["repetitions"]["interactive_latency"]
    warm_up = QUICK_WARM_UP if quick else int(rep["warm_up"])
    reps = QUICK_REPETITIONS if quick else int(rep["measured_min"])
    graph = inputs["fixtures"]["synthetic_graph_500_2000"]

    metrics: dict[str, Any] = {}

    samples, model = measure(
        lambda: build_reference_graph(graph["seed"], graph["node_count"], graph["edge_count"]),
        warm_up,
        reps,
    )
    metrics["build_reference_graph_ms"] = summarise(samples)

    snapshot = SnapshotMessage(stream_id="bench-stream-0", seq=model.sequence, model=model)
    samples, payload = measure(lambda: snapshot.model_dump_json(), warm_up, reps)
    metrics["snapshot_serialise_json_ms"] = summarise(samples)
    metrics["snapshot_json_bytes"] = len(payload.encode("utf-8"))

    samples, _ = measure(lambda: project_node_graph(model), warm_up, reps)
    metrics["project_node_graph_ms"] = summarise(samples)

    # Every delta is timed individually (the D70 path deep-copies and re-validates the model),
    # after ``warm_up`` untimed deltas, so n equals the measured repetition count.
    deltas = _delta_stream(snapshot, warm_up + reps)
    tracker = StreamTracker()
    tracker.apply_snapshot(snapshot)
    delta_samples: list[float] = []
    for i, delta in enumerate(deltas):
        start = time.perf_counter()
        result = tracker.apply_delta(delta)
        elapsed = (time.perf_counter() - start) * 1000.0
        if result != "applied":
            raise RuntimeError(f"delta {delta.seq} rejected: {result} ({tracker.last_error})")
        if i >= warm_up:
            delta_samples.append(elapsed)
    metrics["apply_delta_ms"] = summarise(delta_samples)

    nodes, edges = project_node_graph(model)
    return {
        "schema_version": 1,
        "requirement_ids": ["D27", "D72"],
        "task_ids": ["P0-15"],
        "scenario_ids": ["E03"],
        "status": "reference_candidate" if reference else "harness_smoke",
        "claim": (
            "Candidate reference run; valid only on the recorded reference host."
            if reference
            else "Harness smoke only. Not a performance claim and not a reference measurement."
        ),
        "design_revision": inputs["design_revision"],
        "commit": _git_commit(),
        "environment": _environment(),
        "inputs": {
            "seed": graph["seed"],
            "fixture_id": "synthetic_graph_500_2000",
            "fixture_sha256": graph["sha256"],
            "node_count": len(nodes),
            "edge_count": len(edges),
            "warm_up": warm_up,
            "repetitions": reps,
            "quick": quick,
        },
        "metrics": metrics,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Core-only smoke benchmarks (P0-15, E03).")
    parser.add_argument("--quick", action="store_true", help="Tiny counts for tests.")
    parser.add_argument(
        "--reference",
        action="store_true",
        help="Mark the result a reference candidate (only on the recorded reference host).",
    )
    parser.add_argument("--output", type=Path, help="Write JSON here instead of stdout.")
    args = parser.parse_args(argv)
    record = run(quick=args.quick, reference=args.reference)
    text = json.dumps(record, indent=2, sort_keys=True) + "\n"
    if args.output is not None:
        args.output.write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
