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

## Evidence run

All CI evidence in the matrix comes from one run: `CI` run `50899187222` (push to `main`, 2026-12-21), commit `bf6a169`. The probe JSON is read from the job logs.

| Job | Runner OS | Arch | ROS | System Python |
| --- | --- | --- | --- | --- |
| `157114959839` | Ubuntu 22.04.5 | x86_64 | Humble | 3.10.12 |
| `157114959926` | Ubuntu 24.04.5 | x86_64 | Jazzy | 3.12.3 |
| `157114959616` | Ubuntu 22.04.5 | aarch64 | Humble | 3.10.12 |
| `157114959640` | Ubuntu 24.04.5 | aarch64 | Jazzy | 3.12.3 |

These are GitHub-hosted runners, not reference hardware. The probe's `rosbags_version` is `null` because it runs in the system Python; the rosbags version comes from the job's locked install step.

## Reference Combination Matrix

Each candidate Zenoh option (`zenoh-bridge-ros2dds` and `rmw_zenoh`) is tracked separately per distro and architecture (D35).

Every feature has exactly one row per reference tuple (`REFERENCE_COMBINATIONS`); results are never extrapolated across distro or architecture. This table is parsed by `core/kinevium_core/test/test_compat_matrix.py` (D72 scenario 6), which rejects a `verified` row whose evidence does not name the same distro, OS and architecture. Reviewers are recorded in the separate [review record](#review-record).

| Feature | Distro | OS | Arch | Status | Evidence | Notes |
| --- | --- | --- | --- | --- | --- | --- |
| `python3-websockets (apt package presence)` | humble | 22.04 | x86_64 | `verified` | ci run 50899187222 · job 157114959839 "core (humble, ubuntu-22.04)" · @bf6a169 | probe JSON and `dpkg-query` in the job log: `9.1-1` (presence and version only, not behaviour) |
| `python3-websockets (apt package presence)` | jazzy | 24.04 | x86_64 | `verified` | ci run 50899187222 · job 157114959926 "core (jazzy, ubuntu-24.04)" · @bf6a169 | probe JSON and `dpkg-query` in the job log: `10.4-1` (presence and version only, not behaviour) |
| `python3-websockets (apt package presence)` | humble | 22.04 | aarch64 | `verified` | ci run 50899187222 · job 157114959616 "core (humble, ubuntu-22.04-arm)" · @bf6a169 | probe JSON and `dpkg-query` in the job log: `9.1-1` (presence and version only, not behaviour) |
| `python3-websockets (apt package presence)` | jazzy | 24.04 | aarch64 | `verified` | ci run 50899187222 · job 157114959640 "core (jazzy, ubuntu-24.04-arm)" · @bf6a169 | probe JSON and `dpkg-query` in the job log: `10.4-1` (presence and version only, not behaviour) |
| `python3-cryptography (apt package presence)` | humble | 22.04 | x86_64 | `verified` | ci run 50899187222 · job 157114959839 "core (humble, ubuntu-22.04)" · @bf6a169 | probe JSON and `dpkg-query` in the job log: `3.4.8-1ubuntu2.4` (presence and version only, not behaviour) |
| `python3-cryptography (apt package presence)` | jazzy | 24.04 | x86_64 | `verified` | ci run 50899187222 · job 157114959926 "core (jazzy, ubuntu-24.04)" · @bf6a169 | probe JSON and `dpkg-query` in the job log: `41.0.7-4ubuntu0.4` (presence and version only, not behaviour) |
| `python3-cryptography (apt package presence)` | humble | 22.04 | aarch64 | `verified` | ci run 50899187222 · job 157114959616 "core (humble, ubuntu-22.04-arm)" · @bf6a169 | probe JSON and `dpkg-query` in the job log: `3.4.8-1ubuntu2.4` (presence and version only, not behaviour) |
| `python3-cryptography (apt package presence)` | jazzy | 24.04 | aarch64 | `verified` | ci run 50899187222 · job 157114959640 "core (jazzy, ubuntu-24.04-arm)" · @bf6a169 | probe JSON and `dpkg-query` in the job log: `41.0.7-4ubuntu0.4` (presence and version only, not behaviour) |
| `bubblewrap (apt package presence)` | humble | 22.04 | x86_64 | `verified` | ci run 50899187222 · job 157114959839 "core (humble, ubuntu-22.04)" · @bf6a169 | probe JSON and `dpkg-query` in the job log: `0.6.1-1ubuntu0.3` (presence and version only, not behaviour) |
| `bubblewrap (apt package presence)` | jazzy | 24.04 | x86_64 | `verified` | ci run 50899187222 · job 157114959926 "core (jazzy, ubuntu-24.04)" · @bf6a169 | probe JSON and `dpkg-query` in the job log: `0.9.0-1ubuntu0.3` (presence and version only, not behaviour) |
| `bubblewrap (apt package presence)` | humble | 22.04 | aarch64 | `verified` | ci run 50899187222 · job 157114959616 "core (humble, ubuntu-22.04-arm)" · @bf6a169 | probe JSON and `dpkg-query` in the job log: `0.6.1-1ubuntu0.3` (presence and version only, not behaviour) |
| `bubblewrap (apt package presence)` | jazzy | 24.04 | aarch64 | `verified` | ci run 50899187222 · job 157114959640 "core (jazzy, ubuntu-24.04-arm)" · @bf6a169 | probe JSON and `dpkg-query` in the job log: `0.9.0-1ubuntu0.3` (presence and version only, not behaviour) |
| `kinevium_agent compat API smoke tests (websockets mTLS loopback, cryptography certs)` | humble | 22.04 | x86_64 | `verified` | ci run 50899187222 · job 157114959839 "core (humble, ubuntu-22.04)" · @bf6a169 | `colcon test kinevium_agent` in bare system Python 3.10.12: 49 tests, 0 errors, 0 failures, 0 skipped (includes `test/test_compat.py`) |
| `kinevium_agent compat API smoke tests (websockets mTLS loopback, cryptography certs)` | jazzy | 24.04 | x86_64 | `verified` | ci run 50899187222 · job 157114959926 "core (jazzy, ubuntu-24.04)" · @bf6a169 | `colcon test kinevium_agent` in bare system Python 3.12.3: 49 tests, 0 errors, 0 failures, 0 skipped (includes `test/test_compat.py`) |
| `kinevium_agent compat API smoke tests (websockets mTLS loopback, cryptography certs)` | humble | 22.04 | aarch64 | `verified` | ci run 50899187222 · job 157114959616 "core (humble, ubuntu-22.04-arm)" · @bf6a169 | `colcon test kinevium_agent` in bare system Python 3.10.12: 49 tests, 0 errors, 0 failures, 0 skipped (includes `test/test_compat.py`) |
| `kinevium_agent compat API smoke tests (websockets mTLS loopback, cryptography certs)` | jazzy | 24.04 | aarch64 | `verified` | ci run 50899187222 · job 157114959640 "core (jazzy, ubuntu-24.04-arm)" · @bf6a169 | `colcon test kinevium_agent` in bare system Python 3.12.3: 49 tests, 0 errors, 0 failures, 0 skipped (includes `test/test_compat.py`) |
| `bubblewrap user-namespace probe` | humble | 22.04 | x86_64 | `verified` | ci run 50899187222 · job 157114959839 "core (humble, ubuntu-22.04)" · @bf6a169 | probe `bwrap_userns_ok: true` (bubblewrap 0.6.1-1ubuntu0.3), the AppArmor userns restriction was not active on this runner; GitHub-hosted runner only |
| `bubblewrap user-namespace probe` | jazzy | 24.04 | x86_64 | `verified` | ci run 50899187222 · job 157114959926 "core (jazzy, ubuntu-24.04)" · @bf6a169 | probe `bwrap_userns_ok: true` (bubblewrap 0.9.0-1ubuntu0.3), after the CI step loaded a scoped AppArmor `userns` profile for `/usr/bin/bwrap`; not verified on a stock 24.04 restriction; GitHub-hosted runner only |
| `bubblewrap user-namespace probe` | humble | 22.04 | aarch64 | `verified` | ci run 50899187222 · job 157114959616 "core (humble, ubuntu-22.04-arm)" · @bf6a169 | probe `bwrap_userns_ok: true` (bubblewrap 0.6.1-1ubuntu0.3), the AppArmor userns restriction was not active on this runner; GitHub-hosted runner only |
| `bubblewrap user-namespace probe` | jazzy | 24.04 | aarch64 | `verified` | ci run 50899187222 · job 157114959640 "core (jazzy, ubuntu-24.04-arm)" · @bf6a169 | probe `bwrap_userns_ok: true` (bubblewrap 0.9.0-1ubuntu0.3), after the CI step loaded a scoped AppArmor `userns` profile for `/usr/bin/bwrap`; not verified on a stock 24.04 restriction; GitHub-hosted runner only |
| `rosbags typestore CDR round-trip (Stores.ROS2_HUMBLE and ROS2_JAZZY)` | humble | 22.04 | x86_64 | `verified` | ci run 50899187222 · job 157114959839 "core (humble, ubuntu-22.04)" · @bf6a169 | `test_mixed_robot_interfaces_roundtrip[humble]` and `[jazzy]` PASSED; rosbags 0.11.11, Python 3.10.12; typestore only, no ROS 2 serialisation involved |
| `rosbags typestore CDR round-trip (Stores.ROS2_HUMBLE and ROS2_JAZZY)` | jazzy | 24.04 | x86_64 | `verified` | ci run 50899187222 · job 157114959926 "core (jazzy, ubuntu-24.04)" · @bf6a169 | `test_mixed_robot_interfaces_roundtrip[humble]` and `[jazzy]` PASSED; rosbags 0.11.11, Python 3.12.3; typestore only, no ROS 2 serialisation involved |
| `rosbags typestore CDR round-trip (Stores.ROS2_HUMBLE and ROS2_JAZZY)` | humble | 22.04 | aarch64 | `verified` | ci run 50899187222 · job 157114959616 "core (humble, ubuntu-22.04-arm)" · @bf6a169 | `test_mixed_robot_interfaces_roundtrip[humble]` and `[jazzy]` PASSED; rosbags 0.11.11, Python 3.10.12; typestore only, no ROS 2 serialisation involved |
| `rosbags typestore CDR round-trip (Stores.ROS2_HUMBLE and ROS2_JAZZY)` | jazzy | 24.04 | aarch64 | `verified` | ci run 50899187222 · job 157114959640 "core (jazzy, ubuntu-24.04-arm)" · @bf6a169 | `test_mixed_robot_interfaces_roundtrip[humble]` and `[jazzy]` PASSED; rosbags 0.11.11, Python 3.12.3; typestore only, no ROS 2 serialisation involved |
| `rosbags vs ROS-generated type support (SensorFrame only)` | humble | 22.04 | x86_64 | `verified` | ci run 50899187222 · job 157114959839 "core (humble, ubuntu-22.04)" · @bf6a169 | `test_crosscheck_against_ros2_generated_typesupport[SensorFrame]` PASSED; rosbags 0.11.11, Python 3.10.12 |
| `rosbags vs ROS-generated type support (SensorFrame only)` | jazzy | 24.04 | x86_64 | `verified` | ci run 50899187222 · job 157114959926 "core (jazzy, ubuntu-24.04)" · @bf6a169 | `test_crosscheck_against_ros2_generated_typesupport[SensorFrame]` PASSED; rosbags 0.11.11, Python 3.12.3 |
| `rosbags vs ROS-generated type support (SensorFrame only)` | humble | 22.04 | aarch64 | `verified` | ci run 50899187222 · job 157114959616 "core (humble, ubuntu-22.04-arm)" · @bf6a169 | `test_crosscheck_against_ros2_generated_typesupport[SensorFrame]` PASSED; rosbags 0.11.11, Python 3.10.12 |
| `rosbags vs ROS-generated type support (SensorFrame only)` | jazzy | 24.04 | aarch64 | `verified` | ci run 50899187222 · job 157114959640 "core (jazzy, ubuntu-24.04-arm)" · @bf6a169 | `test_crosscheck_against_ros2_generated_typesupport[SensorFrame]` PASSED; rosbags 0.11.11, Python 3.12.3 |
| `rosbags vs ROS-generated type support (Detection, DetectionArray, SetMode req/resp, NavigateTrack goal/result/feedback)` | humble | 22.04 | x86_64 | `verified` | ci run 50899187222 · job 157114959839 "core (humble, ubuntu-22.04)" · @bf6a169 | `test_crosscheck_against_ros2_generated_typesupport` PASSED for `Detection`, `DetectionArray`, `SetMode_Request`, `SetMode_Response`, `NavigateTrack_Goal`, `_Result` and `_Feedback`; rosbags 0.11.11 |
| `rosbags vs ROS-generated type support (Detection, DetectionArray, SetMode req/resp, NavigateTrack goal/result/feedback)` | jazzy | 24.04 | x86_64 | `verified` | ci run 50899187222 · job 157114959926 "core (jazzy, ubuntu-24.04)" · @bf6a169 | `test_crosscheck_against_ros2_generated_typesupport` PASSED for `Detection`, `DetectionArray`, `SetMode_Request`, `SetMode_Response`, `NavigateTrack_Goal`, `_Result` and `_Feedback`; rosbags 0.11.11 |
| `rosbags vs ROS-generated type support (Detection, DetectionArray, SetMode req/resp, NavigateTrack goal/result/feedback)` | humble | 22.04 | aarch64 | `verified` | ci run 50899187222 · job 157114959616 "core (humble, ubuntu-22.04-arm)" · @bf6a169 | `test_crosscheck_against_ros2_generated_typesupport` PASSED for `Detection`, `DetectionArray`, `SetMode_Request`, `SetMode_Response`, `NavigateTrack_Goal`, `_Result` and `_Feedback`; rosbags 0.11.11 |
| `rosbags vs ROS-generated type support (Detection, DetectionArray, SetMode req/resp, NavigateTrack goal/result/feedback)` | jazzy | 24.04 | aarch64 | `verified` | ci run 50899187222 · job 157114959640 "core (jazzy, ubuntu-24.04-arm)" · @bf6a169 | `test_crosscheck_against_ros2_generated_typesupport` PASSED for `Detection`, `DetectionArray`, `SetMode_Request`, `SetMode_Response`, `NavigateTrack_Goal`, `_Result` and `_Feedback`; rosbags 0.11.11 |
| `rosbag2-storage-mcap (apt package presence)` | humble | 22.04 | x86_64 | `verified` | ci run 50899187222 · job 157114959839 "core (humble, ubuntu-22.04)" · @bf6a169 | probe JSON: `ros-humble-rosbag2-storage-mcap 0.15.17-1jammy.20261110.121520` installed (presence only) (D36) |
| `rosbag2-storage-mcap (apt package presence)` | jazzy | 24.04 | x86_64 | `verified` | ci run 50899187222 · job 157114959926 "core (jazzy, ubuntu-24.04)" · @bf6a169 | probe JSON: `ros-jazzy-rosbag2-storage-mcap 0.26.11-1noble.20261105.125916` installed (presence only) (D36) |
| `rosbag2-storage-mcap (apt package presence)` | humble | 22.04 | aarch64 | `verified` | ci run 50899187222 · job 157114959616 "core (humble, ubuntu-22.04-arm)" · @bf6a169 | probe JSON: `ros-humble-rosbag2-storage-mcap 0.15.17-1jammy.20261106.183346` installed (presence only) (D36) |
| `rosbag2-storage-mcap (apt package presence)` | jazzy | 24.04 | aarch64 | `verified` | ci run 50899187222 · job 157114959640 "core (jazzy, ubuntu-24.04-arm)" · @bf6a169 | probe JSON: `ros-jazzy-rosbag2-storage-mcap 0.26.11-1noble.20261106.020513` installed (presence only) (D36) |
| `mcap_recording write/read-back (`rosbag2_py`)` | humble | 22.04 | x86_64 | `verified` | ci run 50899187222 · job 157114959839 "core (humble, ubuntu-22.04)" · @bf6a169 | probe `mcap_roundtrip_ok: true`: one `std_msgs/msg/String`-typed message written and read back with `rosbag2_py`; no sustained recording, loss or size test |
| `mcap_recording write/read-back (`rosbag2_py`)` | jazzy | 24.04 | x86_64 | `verified` | ci run 50899187222 · job 157114959926 "core (jazzy, ubuntu-24.04)" · @bf6a169 | probe `mcap_roundtrip_ok: true`: one `std_msgs/msg/String`-typed message written and read back with `rosbag2_py`; no sustained recording, loss or size test |
| `mcap_recording write/read-back (`rosbag2_py`)` | humble | 22.04 | aarch64 | `verified` | ci run 50899187222 · job 157114959616 "core (humble, ubuntu-22.04-arm)" · @bf6a169 | probe `mcap_roundtrip_ok: true`: one `std_msgs/msg/String`-typed message written and read back with `rosbag2_py`; no sustained recording, loss or size test |
| `mcap_recording write/read-back (`rosbag2_py`)` | jazzy | 24.04 | aarch64 | `verified` | ci run 50899187222 · job 157114959640 "core (jazzy, ubuntu-24.04-arm)" · @bf6a169 | probe `mcap_roundtrip_ok: true`: one `std_msgs/msg/String`-typed message written and read back with `rosbag2_py`; no sustained recording, loss or size test |
| `zenoh-bridge-ros2dds (presence probe only)` | humble | 22.04 | x86_64 | `untested` | — | Probe on `bf6a169` found the package not installed on the runner; it does not query APT availability, and no behaviour or lossy-link test exists (D35) |
| `zenoh-bridge-ros2dds (presence probe only)` | jazzy | 24.04 | x86_64 | `untested` | — | Probe on `bf6a169` found the package not installed on the runner; it does not query APT availability, and no behaviour or lossy-link test exists (D35) |
| `zenoh-bridge-ros2dds (presence probe only)` | humble | 22.04 | aarch64 | `untested` | — | Probe on `bf6a169` found the package not installed on the runner; it does not query APT availability, and no behaviour or lossy-link test exists (D35) |
| `zenoh-bridge-ros2dds (presence probe only)` | jazzy | 24.04 | aarch64 | `untested` | — | Probe on `bf6a169` found the package not installed on the runner; it does not query APT availability, and no behaviour or lossy-link test exists (D35) |
| `rmw_zenoh (`rmw-zenoh-cpp`, presence probe only)` | humble | 22.04 | x86_64 | `untested` | — | Probe on `bf6a169` found the package not installed on the runner; it does not query APT availability, and no behaviour or lossy-link test exists (D35) |
| `rmw_zenoh (`rmw-zenoh-cpp`, presence probe only)` | jazzy | 24.04 | x86_64 | `untested` | — | Probe on `bf6a169` found the package not installed on the runner; it does not query APT availability, and no behaviour or lossy-link test exists (D35) |
| `rmw_zenoh (`rmw-zenoh-cpp`, presence probe only)` | humble | 22.04 | aarch64 | `untested` | — | Probe on `bf6a169` found the package not installed on the runner; it does not query APT availability, and no behaviour or lossy-link test exists (D35) |
| `rmw_zenoh (`rmw-zenoh-cpp`, presence probe only)` | jazzy | 24.04 | aarch64 | `untested` | — | Probe on `bf6a169` found the package not installed on the runner; it does not query APT availability, and no behaviour or lossy-link test exists (D35) |

## Review record

Design §23.2 asks for the test run and the reviewer of each supported row. The run is in the Evidence column above. No maintainer has reviewed any row yet. This is a separate table because the matrix parser reads only the seven-column layout.

| Feature (rows above) | Reviewer: humble x86_64 | Reviewer: jazzy x86_64 | Reviewer: humble aarch64 | Reviewer: jazzy aarch64 |
| --- | --- | --- | --- | --- |
| `python3-websockets` presence | pending | pending | pending | pending |
| `python3-cryptography` presence | pending | pending | pending | pending |
| `bubblewrap` presence | pending | pending | pending | pending |
| `kinevium_agent` compat smoke tests | pending | pending | pending | pending |
| `bubblewrap` user-namespace probe | pending | pending | pending | pending |
| `rosbags` typestore round-trip | pending | pending | pending | pending |
| `rosbags` cross-check, `SensorFrame` | pending | pending | pending | pending |
| `rosbags` cross-check, other types | pending | pending | pending | pending |
| `rosbag2-storage-mcap` presence | pending | pending | pending | pending |
| MCAP write/read-back | pending | pending | pending | pending |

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
| `numpy` | `2.5.5` (Python 3.12), `2.2.6` (Python 3.10) | `BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0` | `uv.lock` resolves `numpy 2.2.6` for Python 3.10; CI on Ubuntu 22.04 (Python 3.10.12) passed with it (run 50899187222, jobs 157114959839 and 157114959616) |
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
| Bounded sequences (`float32[<=4]`) | limitation | Parses cleanly, but `rosbags 0.11.11` does **not** enforce the upper bound when serializing/deserializing 5 elements. **Fallback:** decode every recorded element and show it as recorded; nothing is truncated or dropped, and the bound is not checked or reported (`test_rosbags_limitation_fallbacks`) |
| Default field values (`int32 count 5`) | limitation | Parses cleanly, but default value is ignored in AST. **Fallback:** none needed for decoding; CDR carries every field, so the recorded value is always shown (`test_rosbags_limitation_fallbacks`) |
| `wstring` in `.msg` | `unsupported` (limitation) | `rosbags 0.11.11` mis-parses `wstring` as a nested message `pkg/msg/wstring`; `RosbagsDecoder` flags these schemas as `definition_only` |
| Cross-check against ROS 2 `rclpy.serialization` | `verified` on 4 CI jobs | See the matrix above; the test is parametrised over all fixture messages, `SetMode` request/response and `NavigateTrack` goal/result/feedback and uses `ROS_DISTRO` |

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
