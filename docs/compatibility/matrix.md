# Compatibility Matrix

This page records KINEVIUM's evidence-backed platform, transport, storage, and decoder compatibility status.

## Policy (D72)

- A `(feature, distro, arch)` combination is marked `verified` **only** when backed by recorded evidence (base commit, OS, ROS distro, architecture, exact versions, command, and result).
- **No extrapolation:** a result on `x86_64` never implies support on `aarch64` (or vice versa), and a result on ROS 2 Jazzy never implies support on Humble (or vice versa).
- Status vocabulary:
  - `verified` — exercised with recorded evidence on that exact tuple.
  - `untested` — not yet run on that exact tuple (pending CI probe or target hardware).
  - `blocked` — known failure or missing prerequisite prevents verification.
  - `unsupported` — explicitly unavailable or excluded for that tuple.
- Machine-checkable enforcement lives in `core/kinevium_core/kinevium_core/decoding/matrix.py` (`is_feature_supported` returns `True` only for an unambiguous `verified` entry with a non-empty `evidence_ref`).
- Host probing (`scripts/probe_compat.sh`) and MCAP checks (`mcap_check.py`) are strictly read-only and never auto-install packages or switch storage formats silently.

## Host Probe Baseline

Local evidence recorded at `2026-12-21T18:29:52Z` from base commit `eea2190` on the development VM (no ROS 2 installation present):

- **OS:** Ubuntu 24.04.5 LTS (`noble`, `VERSION_ID=24.04`)
- **Architecture:** `x86_64`
- **ROS installation:** none (`/opt/ros` absent, `ROS_DISTRO` unset)
- **System Python:** `3.12.16`
- **Command:** `bash scripts/probe_compat.sh`
- **Observed apt packages:**
  - `python3-websockets`: `10.4-1` (`installed`)
  - `python3-cryptography`: `41.0.7-4ubuntu0.4` (`installed`)
  - `bubblewrap`: `0.9.0-1ubuntu0.3` (`installed`; `bwrap --ro-bind / / --unshare-user -- /bin/true` succeeded, `bwrap_userns_ok: true`)
  - `ros-humble-rosbag2-storage-mcap`: `not_installed`
  - `ros-jazzy-rosbag2-storage-mcap`: `not_installed`
  - `ros-humble-rmw-zenoh-cpp`: `not_installed`
  - `ros-jazzy-rmw-zenoh-cpp`: `not_installed`
  - `zenoh-bridge-ros2dds`: `not_installed` (`zenoh_bridge_status: unavailable`, `rmw_zenoh_status: unavailable`)
- **MCAP smoke test:** `untested` (`ros2` and `rosbag2_py` not installed)

## Reference Combination Matrix

Each candidate Zenoh option (`zenoh-bridge-ros2dds` and `rmw_zenoh`) is tracked separately per distro and architecture (D35).

### Host packages and sandbox (no ROS runtime required)

| Feature | Distro / OS | Arch | Status | Evidence / Versions | Notes |
| --- | --- | --- | --- | --- | --- |
| `python3-websockets` (apt) | Ubuntu 22.04 (Humble target) | `x86_64` | `untested` | — | Pending CI probe |
| `python3-websockets` (apt) | Ubuntu 24.04 (Jazzy target) | `x86_64` | `verified` | `eea2190` · `scripts/probe_compat.sh` · `10.4-1` | Package installed; API tests live in `kinevium_agent` |
| `python3-websockets` (apt) | Ubuntu 22.04 (Humble target) | `aarch64` | `untested` | — | Pending hardware (Jetson / ARM64) |
| `python3-websockets` (apt) | Ubuntu 24.04 (Jazzy target) | `aarch64` | `untested` | — | Pending hardware (Raspberry Pi / ARM64) |
| `python3-cryptography` (apt) | Ubuntu 22.04 (Humble target) | `x86_64` | `untested` | — | Pending CI probe |
| `python3-cryptography` (apt) | Ubuntu 24.04 (Jazzy target) | `x86_64` | `verified` | `eea2190` · `scripts/probe_compat.sh` · `41.0.7-4ubuntu0.4` | Package installed; API tests live in `kinevium_agent` |
| `python3-cryptography` (apt) | Ubuntu 22.04 (Humble target) | `aarch64` | `untested` | — | Pending hardware |
| `python3-cryptography` (apt) | Ubuntu 24.04 (Jazzy target) | `aarch64` | `untested` | — | Pending hardware |
| `bubblewrap` userns probe | Ubuntu 22.04 (Humble target) | `x86_64` | `untested` | — | Pending CI probe |
| `bubblewrap` userns probe | Ubuntu 24.04 (Jazzy target) | `x86_64` | `verified` | `eea2190` · `scripts/probe_compat.sh` · `0.9.0-1ubuntu0.3` | `bwrap --ro-bind / / --unshare-user -- /bin/true` exit 0 |
| `bubblewrap` userns probe | Ubuntu 22.04 (Humble target) | `aarch64` | `untested` | — | Pending hardware |
| `bubblewrap` userns probe | Ubuntu 24.04 (Jazzy target) | `aarch64` | `untested` | — | Pending hardware |

### ROS 2 runtime, MCAP storage, decoder, and Zenoh transports

| Feature | Distro | OS | Arch | Status | Evidence | Notes |
| --- | --- | --- | --- | --- | --- | --- |
| `rosbags` CDR round-trip (typestore only, no ROS 2) | `humble` typestore | `24.04` (dev VM) | `x86_64` | `verified` | `eea2190` · `rosbags 0.11.11` · Python `3.12.16` | Tested `Stores.ROS2_HUMBLE` without ROS 2 installed; generated-type-support cross-check still `untested` |
| `rosbags` CDR round-trip (typestore only, no ROS 2) | `jazzy` typestore | `24.04` (dev VM) | `x86_64` | `verified` | `eea2190` · `rosbags 0.11.11` · Python `3.12.16` | Tested `Stores.ROS2_JAZZY` without ROS 2 installed; generated-type-support cross-check still `untested` |
| `rosbags` vs generated ROS 2 type support | `humble` | `22.04` | `x86_64` | `untested` | — | Pending CI probe with built `mixed_robot_interfaces` |
| `rosbags` vs generated ROS 2 type support | `jazzy` | `24.04` | `x86_64` | `untested` | — | Pending CI probe with built `mixed_robot_interfaces` |
| `rosbags` vs generated ROS 2 type support | `humble` | `22.04` | `aarch64` | `untested` | — | Pending hardware |
| `rosbags` vs generated ROS 2 type support | `jazzy` | `24.04` | `aarch64` | `untested` | — | Pending hardware |
| `mcap_recording` (`rosbag2-storage-mcap`) | `humble` | `22.04` | `x86_64` | `untested` | — | Pending CI probe; Humble requires `sudo apt install ros-humble-rosbag2-storage-mcap` (D36) |
| `mcap_recording` (`rosbag2-storage-mcap`) | `jazzy` | `24.04` | `x86_64` | `untested` | — | Pending CI probe (default storage on Jazzy) |
| `mcap_recording` (`rosbag2-storage-mcap`) | `humble` | `22.04` | `aarch64` | `untested` | — | Pending hardware |
| `mcap_recording` (`rosbag2-storage-mcap`) | `jazzy` | `24.04` | `aarch64` | `untested` | — | Pending hardware |
| `zenoh-bridge-ros2dds` | `humble` | `22.04` | `x86_64` | `untested` | — | Pending CI probe |
| `zenoh-bridge-ros2dds` | `jazzy` | `24.04` | `x86_64` | `untested` | — | Pending CI probe (absent on dev VM: `unavailable`) |
| `zenoh-bridge-ros2dds` | `humble` | `22.04` | `aarch64` | `untested` | — | Pending hardware |
| `zenoh-bridge-ros2dds` | `jazzy` | `24.04` | `aarch64` | `untested` | — | Pending hardware |
| `rmw_zenoh` (`rmw-zenoh-cpp`) | `humble` | `22.04` | `x86_64` | `untested` | — | Pending CI probe |
| `rmw_zenoh` (`rmw-zenoh-cpp`) | `jazzy` | `24.04` | `x86_64` | `untested` | — | Pending CI probe (absent on dev VM: `unavailable`) |
| `rmw_zenoh` (`rmw-zenoh-cpp`) | `humble` | `22.04` | `aarch64` | `untested` | — | Pending hardware |
| `rmw_zenoh` (`rmw-zenoh-cpp`) | `jazzy` | `24.04` | `aarch64` | `untested` | — | Pending hardware |

## MCAP Storage Requirement on Humble (D36)

KINEVIUM records sessions in **MCAP** on both Humble and Jazzy. When `check_mcap_plugin("humble")` does not detect `rosbag2_storage_mcap` (via `rosbag2_py`, `ament_index`, or `dpkg-query`), it refuses to start recording rather than silently switching to SQLite and returns the exact diagnostic command:

```bash
sudo apt install ros-humble-rosbag2-storage-mcap
```

KINEVIUM never runs `apt` or `sudo` itself.

## `rosbags` Phase 0 Verification (D32, §7.4)

Verified locally in an isolated temporary environment via `uv run --no-project --with rosbags --with pytest` (without modifying `pyproject.toml` or `uv.lock`).

### Version & Licence Check

- **Package:** `rosbags` **`0.11.11`**
- **SPDX `License-Expression` (from installed wheel `METADATA`):** `Apache-2.0`
- **Wheel license file:** `rosbags-0.11.11.dist-info/licenses/LICENSE.txt` (Apache License Version 2.0, January 2004). No separate `NOTICE` file is present in the wheel.
- **`Requires-Python`:** `>=3.10`
- **MIT redistribution compatibility:** Apache-2.0 is compatible with MIT-licensed redistribution. When bundling or redistributing `rosbags` (e.g., offline AppImage wheels), retain the Apache-2.0 license text, preserve copyright notices, state any modifications, and list `rosbags` plus its transitive dependencies in third-party notices.

Transitive dependencies resolved under Python `3.12.16` (from installed wheel `METADATA`):

| Package | Version | License Metadata | Note |
| --- | --- | --- | --- |
| `apsw` | `3.55.0.0` | `any-OSI` (wheel `LICENSE` is zlib-style permissive) | Retain `LICENSE` in third-party notices |
| `backports.zstd` | `1.9.0` | `PSF-2.0` | Only required for Python `< 3.14` |
| `lz4` | `4.4.5` | `BSD License` classifier | Retain notice |
| `numpy` | `2.5.5` | `BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0` | `numpy 2.5.5` has `Requires-Python: >=3.12`; Python 3.10 environments (Ubuntu 22.04 / Humble) must resolve a Python-3.10-compatible `numpy` (untested here) |
| `ruamel.yaml` | `0.19.1` | `MIT` | Retain notice |
| `typing_extensions` | `4.16.0` | `PSF-2.0` | Only required for Python `< 3.12` |

### Interface Coverage & Observed Limitations

Tested against `examples/mixed_robot_ws/src/mixed_robot_interfaces/` (`SensorFrame.msg`, `Detection.msg`, `DetectionArray.msg`, `SetMode.srv`, `NavigateTrack.action`) and synthetic OMG `.idl` input:

| Construct | Result | Notes |
| --- | --- | --- |
| Nested messages (`DetectionArray` → `SensorFrame`, `Detection[]`, `std_msgs/Header`) | `verified` (typestore round-trip) | Unqualified same-package refs resolve cleanly |
| Fixed / bounded arrays (`float32[4]`) | `verified` (typestore round-trip) | Wrong length raises `SerdeError` |
| Unbounded sequences (`float64[]`, `Detection[]`) | `verified` (typestore round-trip) | Works cleanly |
| Constants (`STATUS_OK=0`, `STATUS_DEGRADED=1`, `MODE_IDLE=0`, `MODE_ACTIVE=1`) | `verified` (typestore round-trip) | Exposed in `DecodedMessage.constants` and stripped from `DecodedMessage.fields` |
| `.srv` split (`SetMode.srv` → `SetMode_Request`, `SetMode_Response`) | `verified` with workaround | Raw `.srv` with `---` fails in `get_types_from_msg`; `RosbagsDecoder` splits on `---` and re-keys `/srv/msg/` back to `/srv/` because `rosbags.typesys.msg.normalize_msgtype` only whitelists `msg` and `action` |
| `.action` split (`NavigateTrack.action` → `Goal`, `Result`, `Feedback`) | `verified` (typestore round-trip) | Splits on `---`; `rosbags` preserves `/action/` |
| `.idl` (`module`, `struct`, `_Constants`, `sequence<T, N>`, fixed array, `string<N>`, `@default`) | `verified` (typestore round-trip) | `@default` parses without error; default value is not populated in AST |
| `RIHS01` type hashing | `verified` (format check) | `Store.hash_rihs01()` returns `RIHS01_<64hex>` on `rosbags` 0.10+/0.11+; disabled on legacy 0.9.x |
| Bounded sequences (`float32[<=4]`) | limitation | Parses cleanly, but `rosbags 0.11.11` does **not** enforce the upper bound when serializing/deserializing 5 elements |
| Default field values (`int32 count 5`) | limitation | Parses cleanly, but default value is ignored in AST |
| `wstring` in `.msg` | `unsupported` (limitation) | `rosbags 0.11.11` mis-parses `wstring` as a nested message `pkg/msg/wstring`; `RosbagsDecoder` flags these schemas as `definition_only` |
| Cross-check against ROS 2 `rclpy.serialization` | `untested` | Test is implemented (`test_crosscheck_against_ros2_generated_typesupport`) and skipped until ROS 2 + `mixed_robot_interfaces` are built in CI |

`RosbagsDecoder` also supports graceful fallback when `rosbags` is not installed (`definition_only` for recorded definitions, `unresolved` for unknown schemas) and includes a thin compatibility adapter for `rosbags` 0.9.x module-level APIs (`test_legacy_0_9_backend_adapter`).

### Preview-Rate Throughput Benchmark

Measured on Ubuntu 24.04.5 LTS (`x86_64`), Python `3.12.16`, `rosbags 0.11.11`, via:

```bash
PYTHONPATH=core/kinevium_core uv run --no-project --with rosbags --with pytest \
  pytest -s -v core/kinevium_core/test/test_rosbags_compat.py
```

| Workload | Payload Size | Iterations | Measured Rate | Avg Latency | Design Target (§7.4 / §10) |
| --- | --- | --- | --- | --- | --- |
| Ordinary `SensorFrame` (16 `float64` measurements) | `212 B` | `500` | **`5,753.8 Hz`** | `0.174 ms/msg` | `>= 5 Hz` |
| Heavy `DetectionArray` (100 detections, 4,096 `float64` measurements) | `36,456 B` | `50` | **`660.0 Hz`** | `1.515 ms/msg` | `>= 1 Hz` |

Measurements include `RosbagsDecoder.decode()` end-to-end cost: CDR deserialization, conversion to plain Python dicts/lists, constant extraction, and `hash_rihs01` computation. These figures reflect only this `x86_64` Python `3.12.16` host and must be re-measured on Ubuntu 22.04 / Python 3.10 and ARM64 targets before claiming target-platform performance.

## Reproducing Checks

```bash
# Host compatibility probe (read-only JSON)
bash -n scripts/probe_compat.sh && bash scripts/probe_compat.sh | python3 -m json.tool

# Isolated rosbags decoder verification (does not modify uv.lock)
PYTHONPATH=core/kinevium_core uv run --no-project --with rosbags --with pytest \
  pytest -s -v core/kinevium_core/test/test_rosbags_compat.py

# Standard dev-environment tests (passes with or without rosbags installed)
PYTHONPATH=core/kinevium_core uv run --locked pytest -v \
  core/kinevium_core/test/test_rosbags_compat.py \
  core/kinevium_core/test/test_compat_matrix.py
```
