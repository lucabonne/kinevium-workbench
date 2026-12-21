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

Every feature has exactly one row per reference tuple (`REFERENCE_COMBINATIONS`); results are never extrapolated across distro or architecture. This table is parsed by `core/kinevium_core/test/test_compat_matrix.py` (D72 scenario 6), which rejects a `verified` row whose evidence does not name the same distro, OS and architecture. Evidence is taken from CI job logs; the `compat-probe-*` JSON artifacts could not be downloaded when this table was rebuilt, so values only present there stay `untested`.

| Feature | Distro | OS | Arch | Status | Evidence | Notes |
| --- | --- | --- | --- | --- | --- | --- |
| `python3-websockets (apt package presence)` | humble | 22.04 | x86_64 | `verified` | ci run 50874353277 · job 157029209498 "core (humble, ubuntu-22.04)" · @3bae4b0 | `dpkg-query` in the CI step 'Build and test kinevium_agent in bare system Python' printed `9.1-1` (presence/version only, not behaviour) |
| `python3-websockets (apt package presence)` | jazzy | 24.04 | x86_64 | `verified` | ci run 50874353277 · job 157029209869 "core (jazzy, ubuntu-24.04)" · @3bae4b0 | `dpkg-query` in the CI step 'Build and test kinevium_agent in bare system Python' printed `10.4-1` (presence/version only, not behaviour) |
| `python3-websockets (apt package presence)` | humble | 22.04 | aarch64 | `verified` | ci run 50874353277 · job 157029209805 "core (humble, ubuntu-22.04-arm)" · @3bae4b0 | `dpkg-query` in the CI step 'Build and test kinevium_agent in bare system Python' printed `9.1-1` (presence/version only, not behaviour) |
| `python3-websockets (apt package presence)` | jazzy | 24.04 | aarch64 | `verified` | ci run 50874353277 · job 157029209727 "core (jazzy, ubuntu-24.04-arm)" · @3bae4b0 | `dpkg-query` in the CI step 'Build and test kinevium_agent in bare system Python' printed `10.4-1` (presence/version only, not behaviour) |
| `python3-cryptography (apt package presence)` | humble | 22.04 | x86_64 | `verified` | ci run 50874353277 · job 157029209498 "core (humble, ubuntu-22.04)" · @3bae4b0 | `dpkg-query` in the CI step 'Build and test kinevium_agent in bare system Python' printed `3.4.8-1ubuntu2.4` (presence/version only, not behaviour) |
| `python3-cryptography (apt package presence)` | jazzy | 24.04 | x86_64 | `verified` | ci run 50874353277 · job 157029209869 "core (jazzy, ubuntu-24.04)" · @3bae4b0 | `dpkg-query` in the CI step 'Build and test kinevium_agent in bare system Python' printed `41.0.7-4ubuntu0.4` (presence/version only, not behaviour) |
| `python3-cryptography (apt package presence)` | humble | 22.04 | aarch64 | `verified` | ci run 50874353277 · job 157029209805 "core (humble, ubuntu-22.04-arm)" · @3bae4b0 | `dpkg-query` in the CI step 'Build and test kinevium_agent in bare system Python' printed `3.4.8-1ubuntu2.4` (presence/version only, not behaviour) |
| `python3-cryptography (apt package presence)` | jazzy | 24.04 | aarch64 | `verified` | ci run 50874353277 · job 157029209727 "core (jazzy, ubuntu-24.04-arm)" · @3bae4b0 | `dpkg-query` in the CI step 'Build and test kinevium_agent in bare system Python' printed `41.0.7-4ubuntu0.4` (presence/version only, not behaviour) |
| `bubblewrap (apt package presence)` | humble | 22.04 | x86_64 | `verified` | ci run 50874353277 · job 157029209498 "core (humble, ubuntu-22.04)" · @3bae4b0 | `dpkg-query` in the CI step 'Build and test kinevium_agent in bare system Python' printed `0.6.1-1ubuntu0.3` (presence/version only, not behaviour) |
| `bubblewrap (apt package presence)` | jazzy | 24.04 | x86_64 | `verified` | ci run 50874353277 · job 157029209869 "core (jazzy, ubuntu-24.04)" · @3bae4b0 | `dpkg-query` in the CI step 'Build and test kinevium_agent in bare system Python' printed `0.9.0-1ubuntu0.3` (presence/version only, not behaviour) |
| `bubblewrap (apt package presence)` | humble | 22.04 | aarch64 | `verified` | ci run 50874353277 · job 157029209805 "core (humble, ubuntu-22.04-arm)" · @3bae4b0 | `dpkg-query` in the CI step 'Build and test kinevium_agent in bare system Python' printed `0.6.1-1ubuntu0.3` (presence/version only, not behaviour) |
| `bubblewrap (apt package presence)` | jazzy | 24.04 | aarch64 | `verified` | ci run 50874353277 · job 157029209727 "core (jazzy, ubuntu-24.04-arm)" · @3bae4b0 | `dpkg-query` in the CI step 'Build and test kinevium_agent in bare system Python' printed `0.9.0-1ubuntu0.3` (presence/version only, not behaviour) |
| `kinevium_agent compat API smoke tests (websockets mTLS loopback, cryptography certs)` | humble | 22.04 | x86_64 | `verified` | ci run 50875326546 · job 157032642537 "core (humble, ubuntu-22.04)" · @4113801 | PR #24 branch `feat/p0-agent-pairing` (not this branch): `colcon test kinevium_agent` = 40 tests, 0 failures, 0 skipped, system Python 3.10.12 |
| `kinevium_agent compat API smoke tests (websockets mTLS loopback, cryptography certs)` | jazzy | 24.04 | x86_64 | `verified` | ci run 50875326546 · job 157032642853 "core (jazzy, ubuntu-24.04)" · @4113801 | PR #24 branch `feat/p0-agent-pairing` (not this branch): `colcon test kinevium_agent` = 40 tests, 0 failures, 0 skipped, system Python 3.12.3 |
| `kinevium_agent compat API smoke tests (websockets mTLS loopback, cryptography certs)` | humble | 22.04 | aarch64 | `verified` | ci run 50875326546 · job 157032642736 "core (humble, ubuntu-22.04-arm)" · @4113801 | PR #24 branch `feat/p0-agent-pairing` (not this branch): `colcon test kinevium_agent` = 40 tests, 0 failures, 0 skipped, system Python 3.10.12 |
| `kinevium_agent compat API smoke tests (websockets mTLS loopback, cryptography certs)` | jazzy | 24.04 | aarch64 | `verified` | ci run 50875326546 · job 157032642659 "core (jazzy, ubuntu-24.04-arm)" · @4113801 | PR #24 branch `feat/p0-agent-pairing` (not this branch): `colcon test kinevium_agent` = 40 tests, 0 failures, 0 skipped, system Python 3.12.3 |
| `bubblewrap user-namespace probe` | humble | 22.04 | x86_64 | `untested` | — | `bwrap_userns_ok` is in the CI probe artifact, which could not be downloaded from the audit environment; no log line records it |
| `bubblewrap user-namespace probe` | jazzy | 24.04 | x86_64 | `verified` | local @eea2190 · Ubuntu 24.04.5 x86_64 dev VM · `scripts/probe_compat.sh` · bubblewrap 0.9.0-1ubuntu0.3 | `bwrap --ro-bind / / --unshare-user -- /bin/true` exit 0 on the dev VM (no ROS installed); not reproduced on a GitHub runner |
| `bubblewrap user-namespace probe` | humble | 22.04 | aarch64 | `untested` | — | `bwrap_userns_ok` is in the CI probe artifact, which could not be downloaded from the audit environment; no log line records it |
| `bubblewrap user-namespace probe` | jazzy | 24.04 | aarch64 | `untested` | — | `bwrap_userns_ok` is in the CI probe artifact, which could not be downloaded from the audit environment; no log line records it |
| `rosbags typestore CDR round-trip (Stores.ROS2_HUMBLE and ROS2_JAZZY)` | humble | 22.04 | x86_64 | `verified` | ci run 50874353277 · job 157029209498 "core (humble, ubuntu-22.04)" · @3bae4b0 | `test_mixed_robot_interfaces_roundtrip[humble]` and `[jazzy]` PASSED; rosbags 0.11.11, Python 3.10.12; typestore only, no ROS 2 serialisation involved |
| `rosbags typestore CDR round-trip (Stores.ROS2_HUMBLE and ROS2_JAZZY)` | jazzy | 24.04 | x86_64 | `verified` | ci run 50874353277 · job 157029209869 "core (jazzy, ubuntu-24.04)" · @3bae4b0 | `test_mixed_robot_interfaces_roundtrip[humble]` and `[jazzy]` PASSED; rosbags 0.11.11, Python 3.12.3; typestore only, no ROS 2 serialisation involved |
| `rosbags typestore CDR round-trip (Stores.ROS2_HUMBLE and ROS2_JAZZY)` | humble | 22.04 | aarch64 | `verified` | ci run 50874353277 · job 157029209805 "core (humble, ubuntu-22.04-arm)" · @3bae4b0 | `test_mixed_robot_interfaces_roundtrip[humble]` and `[jazzy]` PASSED; rosbags 0.11.11, Python 3.10.12; typestore only, no ROS 2 serialisation involved |
| `rosbags typestore CDR round-trip (Stores.ROS2_HUMBLE and ROS2_JAZZY)` | jazzy | 24.04 | aarch64 | `verified` | ci run 50874353277 · job 157029209727 "core (jazzy, ubuntu-24.04-arm)" · @3bae4b0 | `test_mixed_robot_interfaces_roundtrip[humble]` and `[jazzy]` PASSED; rosbags 0.11.11, Python 3.12.3; typestore only, no ROS 2 serialisation involved |
| `rosbags vs ROS-generated type support (SensorFrame only)` | humble | 22.04 | x86_64 | `verified` | ci run 50874353277 · job 157029209498 "core (humble, ubuntu-22.04)" · @3bae4b0 | `test_crosscheck_against_ros2_generated_typesupport` PASSED on this job; at 3bae4b0 it covered `SensorFrame` only and always used the jazzy typestore, even on Humble |
| `rosbags vs ROS-generated type support (SensorFrame only)` | jazzy | 24.04 | x86_64 | `verified` | ci run 50874353277 · job 157029209869 "core (jazzy, ubuntu-24.04)" · @3bae4b0 | `test_crosscheck_against_ros2_generated_typesupport` PASSED on this job; at 3bae4b0 it covered `SensorFrame` only and always used the jazzy typestore, even on Humble |
| `rosbags vs ROS-generated type support (SensorFrame only)` | humble | 22.04 | aarch64 | `verified` | ci run 50874353277 · job 157029209805 "core (humble, ubuntu-22.04-arm)" · @3bae4b0 | `test_crosscheck_against_ros2_generated_typesupport` PASSED on this job; at 3bae4b0 it covered `SensorFrame` only and always used the jazzy typestore, even on Humble |
| `rosbags vs ROS-generated type support (SensorFrame only)` | jazzy | 24.04 | aarch64 | `verified` | ci run 50874353277 · job 157029209727 "core (jazzy, ubuntu-24.04-arm)" · @3bae4b0 | `test_crosscheck_against_ros2_generated_typesupport` PASSED on this job; at 3bae4b0 it covered `SensorFrame` only and always used the jazzy typestore, even on Humble |
| `rosbags vs ROS-generated type support (Detection, DetectionArray, SetMode req/resp, NavigateTrack goal/result/feedback)` | humble | 22.04 | x86_64 | `untested` | — | Parametrised cross-check added after run 50874353277; no CI run yet |
| `rosbags vs ROS-generated type support (Detection, DetectionArray, SetMode req/resp, NavigateTrack goal/result/feedback)` | jazzy | 24.04 | x86_64 | `untested` | — | Parametrised cross-check added after run 50874353277; no CI run yet |
| `rosbags vs ROS-generated type support (Detection, DetectionArray, SetMode req/resp, NavigateTrack goal/result/feedback)` | humble | 22.04 | aarch64 | `untested` | — | Parametrised cross-check added after run 50874353277; no CI run yet |
| `rosbags vs ROS-generated type support (Detection, DetectionArray, SetMode req/resp, NavigateTrack goal/result/feedback)` | jazzy | 24.04 | aarch64 | `untested` | — | Parametrised cross-check added after run 50874353277; no CI run yet |
| `rosbag2-storage-mcap (apt package presence)` | humble | 22.04 | x86_64 | `verified` | ci run 50874353277 · job 157029209498 "core (humble, ubuntu-22.04)" · @3bae4b0 | installed in the job log: `ros-humble-rosbag2-storage-mcap 0.15.17-1jammy.20261110.121520` (presence only; Humble: explicit apt step, Jazzy: pulled in by the setup-ros step) (D36) |
| `rosbag2-storage-mcap (apt package presence)` | jazzy | 24.04 | x86_64 | `verified` | ci run 50874353277 · job 157029209869 "core (jazzy, ubuntu-24.04)" · @3bae4b0 | installed in the job log: `ros-jazzy-rosbag2-storage-mcap 0.26.11-1noble.20261105.125916` (presence only; Humble: explicit apt step, Jazzy: pulled in by the setup-ros step) (D36) |
| `rosbag2-storage-mcap (apt package presence)` | humble | 22.04 | aarch64 | `verified` | ci run 50874353277 · job 157029209805 "core (humble, ubuntu-22.04-arm)" · @3bae4b0 | installed in the job log: `ros-humble-rosbag2-storage-mcap 0.15.17-1jammy.20261106.183346` (presence only; Humble: explicit apt step, Jazzy: pulled in by the setup-ros step) (D36) |
| `rosbag2-storage-mcap (apt package presence)` | jazzy | 24.04 | aarch64 | `verified` | ci run 50874353277 · job 157029209727 "core (jazzy, ubuntu-24.04-arm)" · @3bae4b0 | installed in the job log: `ros-jazzy-rosbag2-storage-mcap 0.26.11-1noble.20261106.020513` (presence only; Humble: explicit apt step, Jazzy: pulled in by the setup-ros step) (D36) |
| `mcap_recording write/read-back (`rosbag2_py`)` | humble | 22.04 | x86_64 | `untested` | — | `scripts/probe_compat.sh` runs this, but the result was only in the CI artifact JSON (download blocked) and was not asserted at 3bae4b0; probe now exits non-zero on failure under `CI=true`, so the next CI run is the first real evidence |
| `mcap_recording write/read-back (`rosbag2_py`)` | jazzy | 24.04 | x86_64 | `untested` | — | `scripts/probe_compat.sh` runs this, but the result was only in the CI artifact JSON (download blocked) and was not asserted at 3bae4b0; probe now exits non-zero on failure under `CI=true`, so the next CI run is the first real evidence |
| `mcap_recording write/read-back (`rosbag2_py`)` | humble | 22.04 | aarch64 | `untested` | — | `scripts/probe_compat.sh` runs this, but the result was only in the CI artifact JSON (download blocked) and was not asserted at 3bae4b0; probe now exits non-zero on failure under `CI=true`, so the next CI run is the first real evidence |
| `mcap_recording write/read-back (`rosbag2_py`)` | jazzy | 24.04 | aarch64 | `untested` | — | `scripts/probe_compat.sh` runs this, but the result was only in the CI artifact JSON (download blocked) and was not asserted at 3bae4b0; probe now exits non-zero on failure under `CI=true`, so the next CI run is the first real evidence |
| `zenoh-bridge-ros2dds (presence probe only)` | humble | 22.04 | x86_64 | `untested` | — | Not installed by the CI job; the probe only reports presence and no behaviour or lossy-link test exists (D35) |
| `zenoh-bridge-ros2dds (presence probe only)` | jazzy | 24.04 | x86_64 | `untested` | — | Not installed by the CI job; the probe only reports presence and no behaviour or lossy-link test exists (D35) |
| `zenoh-bridge-ros2dds (presence probe only)` | humble | 22.04 | aarch64 | `untested` | — | Not installed by the CI job; the probe only reports presence and no behaviour or lossy-link test exists (D35) |
| `zenoh-bridge-ros2dds (presence probe only)` | jazzy | 24.04 | aarch64 | `untested` | — | Not installed by the CI job; the probe only reports presence and no behaviour or lossy-link test exists (D35) |
| `rmw_zenoh (`rmw-zenoh-cpp`, presence probe only)` | humble | 22.04 | x86_64 | `untested` | — | Not installed by the CI job; the probe only reports presence and no behaviour or lossy-link test exists (D35) |
| `rmw_zenoh (`rmw-zenoh-cpp`, presence probe only)` | jazzy | 24.04 | x86_64 | `untested` | — | Not installed by the CI job; the probe only reports presence and no behaviour or lossy-link test exists (D35) |
| `rmw_zenoh (`rmw-zenoh-cpp`, presence probe only)` | humble | 22.04 | aarch64 | `untested` | — | Not installed by the CI job; the probe only reports presence and no behaviour or lossy-link test exists (D35) |
| `rmw_zenoh (`rmw-zenoh-cpp`, presence probe only)` | jazzy | 24.04 | aarch64 | `untested` | — | Not installed by the CI job; the probe only reports presence and no behaviour or lossy-link test exists (D35) |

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
| `numpy` | `2.5.5` (Python 3.12), `2.2.6` (Python 3.10) | `BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0` | `uv.lock` resolves `numpy 2.2.6` for Python 3.10; CI on Ubuntu 22.04 (Python 3.10.12) passed with it (run 50874353277, jobs 157029209498 and 157029209805) |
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
| Cross-check against ROS 2 `rclpy.serialization` | `SensorFrame` verified on 4 CI jobs; other types `untested` | See the matrix above; the test is now parametrised over all fixture messages, `SetMode` request/response and `NavigateTrack` goal/result/feedback and uses `ROS_DISTRO` |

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
# Host compatibility probe (read-only JSON). With ROS sourced and CI=true (or
# KINEVIUM_REQUIRE_MCAP=1) it exits 2 if the MCAP write/read-back fails.
bash -n scripts/probe_compat.sh && bash scripts/probe_compat.sh | python3 -m json.tool

# Isolated rosbags decoder verification (does not modify uv.lock)
PYTHONPATH=core/kinevium_core uv run --no-project --with rosbags --with pytest \
  pytest -s -v core/kinevium_core/test/test_rosbags_compat.py

# Standard dev-environment tests (passes with or without rosbags installed)
PYTHONPATH=core/kinevium_core uv run --locked pytest -v \
  core/kinevium_core/test/test_rosbags_compat.py \
  core/kinevium_core/test/test_compat_matrix.py
```
