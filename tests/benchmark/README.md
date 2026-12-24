# Reference benchmarks

> **Engineering targets only — not verified performance claims.** All numeric budgets in this directory and in [`reference_benchmarks.json`](reference_benchmarks.json) are **proposed engineering targets** from design specification v0.13 (§10.3, §14.1–§14.3, §15.5). Do not advertise them as verified performance, minimum system requirements, or compatibility claims until measured on the listed reference hardware and validated in Phase 8 (D27, D72).

## Status

Current baseline status for every metric and platform combination: **`target_unmeasured`** (Phase 0 definition baseline, 21 December 2026).

## Reference hardware matrix (§14.1, §14.2, §15.5, D66)

### Target platform combinations

| Profile ID | OS / ROS 2 / Python | Architecture | Reference hardware | Support tier |
|---|---|---|---|---|
| `humble-ubuntu2204-x86_64` | Ubuntu 22.04 / ROS 2 Humble / Python 3.10 | x86-64 | Native Ubuntu 22.04 workstation | Primary reference |
| `jazzy-ubuntu2404-x86_64` | Ubuntu 24.04 / ROS 2 Jazzy / Python 3.12 | x86-64 | Native Ubuntu 24.04 workstation | Primary reference |
| `humble-ubuntu2204-arm64` | Ubuntu 22.04 / ROS 2 Humble / Python 3.10 | ARM64 | NVIDIA Jetson with **JetPack 6** (Ubuntu 22.04). **JetPack 5 (Ubuntu 20.04) is not supported.** | Primary reference |
| `jazzy-ubuntu2404-arm64` | Ubuntu 24.04 / ROS 2 Jazzy / Python 3.12 | ARM64 | Raspberry Pi 4 or 5 with Ubuntu 24.04 | Primary reference |
| Other Linux distributions | Matching supported ROS 2 install | x86-64 / ARM64 | Developer machines (Docker or source) | Best effort (not benchmark-gated) |

### Desktop and agent target envelopes

| Role | Proposed minimum target | Recommended reference |
|---|---|---|
| Desktop CPU | 4-core x86-64 or ARM64 | ≥ 8-core x86-64 or ARM64 |
| Desktop RAM | 4 GB (KINEVIUM + small workspace; robotics stack additional) | ≥ 16 GB for ordinary development |
| Desktop storage | 2 GB free (excluding ROS, workspace/builds, and recordings) | SSD, ≥ 20 GB free for ordinary sessions |
| Desktop graphics | Integrated GPU / compatible renderer (CPU fallback best effort) | Integrated or dedicated GPU with working Linux driver |
| Desktop resolution | 1280×720 usability target | ≥ 1920×1080 |
| Remote agent | Headless x86-64/ARM64, no GPU required for basic monitoring, 1–2 CPU cores, `< 150 MB` incremental RAM (passive observation, excluding ROS and recording/decoding buffers) | Same; high-bandwidth recording, decoding, and multiple domains need additional headroom |

## Fixtures

- **Synthetic graph (`synthetic_graph_500_2000`):** 500 runtime/source nodes (typical graph projection) and ~2,000 visible directed connections including feedback loops, namespaces/groups, and pinned nodes.
- **Mixed workspace (`mixed_robot_ws`):** `examples/mixed_robot_ws` Python + C++ fixture (incremental re-analysis of changed files and affected dependency caches).
- **Indexed session (`indexed_reference_session`):** Recorded session with 10 s graph keyframes, sequenced deltas, SQLite `events.sqlite`, and MCAP bag storage for seek testing.
- **Steady reference topic stream (`steady_reference_topic_stream`):** Known steady-rate stream (e.g., 30 Hz and 100 Hz illustrative rates) measured under identical QoS and observation location for `RATE_LOW` vs `ros2 topic hz` comparison.
- **Heavy preview stream (`heavy_preview_stream`):** High-bandwidth topic fixture to verify UI preview throttling (`≤ 1 Hz` heavy, `≤ 5 Hz` ordinary) and bounded payload caps (note: design §10.3 illustrates uncompressed 1920×1080×3-byte RGB at 30 Hz ≈ 186.6 MB/s ≈ 672 GB/hour; no blanket guarantee exists that 500 nodes each stream video).
- **Multi-domain simulation (`multi_domain_sim`):** Multiple isolated ROS domain contexts with identical FQNs and concurrent collectors.

## Methodology

1. **Separation from unit CI.** Do **not** gate unit/PR CI on frame rates or latency against arbitrary CI virtual GPUs. Run benchmark suites on the dedicated physical reference hardware listed above (or compare dedicated performance jobs against established baselines for the same host). Unit/schema tests remain completely separate from performance runs.
2. **Environment capture.** Record the exact commit SHA, OS release, kernel version, CPU/RAM/GPU model, display resolution, ROS 2 distro, RMW implementation, Python ABI, package versions, power/thermal governor (especially on Jetson/Raspberry Pi), and competing background load.
3. **Warm-up.** Discard warm-up iterations before measurement so JIT, caches, ELK worker startup, and DDS discovery do not skew steady-state statistics. `RATE_LOW` comparison uses the default 5 s warm-up window (§7.3).
4. **Sample size and statistics.** Use the per-benchmark `sample_size` in `reference_benchmarks.json` (minimum 30 timed samples for latency/relayout/seek metrics; 60 s windows across 3 trials for memory and rate metrics). Report **median (p50)** and **p95**, plus `min`, `max`, and sample count `n`. Never report single best-run cherry-picks.
5. **`RATE_LOW` comparison against `ros2 topic hz`.** Run both measurements with **identical QoS profiles, identical observation point** (same host/agent/network path), and a steady reference stream after the 5 s warm-up. Target agreement is within ~5% relative error for that steady reference stream — not a general guarantee for bursty, lossy, or CPU-saturated links.
6. **Recording results (D72, §17.2).** When results are collected in Phase 1/3/5/8, attach reproducible commands, raw outputs, and metadata (`commit`, `os`, `ros_distro`, `arch`, `dependency_versions`, `expected`, `actual`, `reviewer`, `date`). Keep unmeasured, blocked, and unsupported combinations clearly distinguished.

## Frozen inputs (P0-15, scenario E03)

[`benchmark_inputs.json`](benchmark_inputs.json) freezes everything a run needs *before* anything is measured: the seed (`20261221`), fixture generators and their sha256 digests (500-node / 2,000-edge synthetic graph, `mixed_robot_ws` manifest and expected faults, offline demo, reference bag definition and content digest), the ROS environment per reference platform, the per-run reference-host fields, the repetition protocol (5 warm-up, at least 30 measured, median / p95 / worst; 10 clean launches for startup; throughput fields) and an exact start/stop measurement point for every benchmark id. Its status is `frozen_inputs_unmeasured`: it contains no performance result. Fixtures that cannot be produced yet are marked `defined_not_generated` with the phase and what is missing.

```bash
export PYTHONPATH=core/kinevium_core
python -m kinevium_core.benchmark.synthetic_graph --check tests/benchmark/benchmark_inputs.json
python -m kinevium_core.benchmark.reference_bag --check tests/benchmark/benchmark_inputs.json  # needs: uv sync --group compat
python -m kinevium_core.benchmark.reference_bag --out /tmp/reference_bag                    # writes the bag; never committed
uv run --locked pytest tests/benchmark -q
```

### Core smoke harness

`python tests/benchmark/run_core_benchmarks.py [--quick] [--output result.json]` measures only what exists without the UI: building the reference graph, snapshot JSON serialisation (and size), per-delta cost through the D70 `StreamTracker`, and the node-graph projection. It reports median, p95 and worst, and emits an evidence-shaped record (requirements D27/D72, task P0-15, scenario E03) with status `harness_smoke`. Smoke numbers are not performance claims, and the harness never writes into `reference_benchmarks.json`.

### Reference host caveat

One reference host is recorded, for `jazzy-ubuntu2404-x86_64` (`reference_host.status` is `first_reference_run_recorded`). Its first run on 2026-12-24 covers only the core harness above; see the [P0-15 record](../../docs/maintainers/evidence/p0-15-e03.md). The UI benchmarks and the other platforms remain unmeasured. GitHub-hosted runners may be used only as a harness smoke host and are never a performance reference. Record the fields listed in `reference_host.required_fields` for every run, repeat a stable baseline before changing a threshold, and treat a missing measurement as untested (design §22.5).

## Validation

To validate that `reference_benchmarks.json` is well-formed JSON:

```bash
python3 -m json.tool tests/benchmark/reference_benchmarks.json > /dev/null
```

## Machine-readable definitions

See [`reference_benchmarks.json`](reference_benchmarks.json) for all numeric targets, units, warm-up rules, sample sizes, and storage default references.
