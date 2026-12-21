# mixed_robot_ws

Generic MIT-licensed mobile-robot example workspace used as the main Phase 0 test fixture (Issue #16, design §15.5 and §17.2). All code is original and has no third-party ROS example dependencies.

**Contents:**

- `src/mixed_robot_interfaces/` (`ament_cmake`): custom `.msg` (`SensorFrame`, `Detection`, `DetectionArray`), `.srv` (`SetMode`), and `.action` (`NavigateTrack`) definitions for decoder and schema tests.
- `src/mixed_robot_py/` (`ament_python`): `camera_publisher`, `object_detector`, and configurable `fault_injector` (`rclpy`).
- `src/mixed_robot_cpp/` (`ament_cmake`): plain executable (`driver_node`), composable component (`mixed_robot_cpp::FilterComponent`), and managed lifecycle node (`motor_lifecycle_node`).
- `src/mixed_robot_bringup/` (`ament_cmake`): cross-format launch files in Python (`robot.launch.py`, `faults_scenario.launch.py`), XML (`perception.launch.xml`), and YAML (`control.launch.yaml`), plus shared `config/robot_params.yaml`.
- `expected_observations.yaml`: machine-readable expectations for nodes, interfaces, topics, services, actions, launch include edges, and all seven deliberate faults.
- `core/kinevium_core/test/test_fixture_structure.py`: static `pytest` suite (no ROS installation required; collected by CI with the core tests).

**Deliberate faults** (each must be matched against `expected_observations.yaml`):

| Fault | Expected check |
|---|---|
| Publisher BEST_EFFORT, subscriber RELIABLE | `QOS_INCOMPATIBLE` |
| Two publishers with different types on one topic | `TYPE_MISMATCH` |
| Publisher remapped away at launch | `DECLARED_NOT_LIVE` |
| Node that exits after 30 s | `MISSING_NODE` / `NODE_CRASHED` |
| Static transform to an orphan frame | `TF_ORPHAN` |
| Two nodes with the same FQN | `DUPLICATE_NODE_NAME` |
| Same FQN in two ROS domains | Kept as separate runtime instances, no warning |

## Target platforms

Designed to build cleanly with `colcon build` on both **ROS 2 Humble (Ubuntu 22.04)** and **ROS 2 Jazzy (Ubuntu 24.04)** on x86-64 and ARM64. Actual `colcon build` verification runs in CI rather than locally on machines without ROS installed.

## Build

```bash
source /opt/ros/${ROS_DISTRO}/setup.bash   # humble or jazzy
colcon build --base-paths examples/mixed_robot_ws/src
source install/setup.bash
```

## Launch modes

### Normal mode (all faults disabled)

```bash
ros2 launch mixed_robot_bringup robot.launch.py
```

`robot.launch.py` includes `perception.launch.xml` (XML) and `control.launch.yaml` (YAML), loading `config/robot_params.yaml`.

### Fault mode (deliberate faults enabled)

```bash
ros2 launch mixed_robot_bringup robot.launch.py enable_faults:=true
```

To shorten the transient node exit delay in fast tests or CI:

```bash
ros2 launch mixed_robot_bringup robot.launch.py enable_faults:=true exit_after_s:=5.0
```

To include the `rclcpp_components` container hosting `mixed_robot_cpp::FilterComponent` alongside fault mode:

```bash
ros2 launch mixed_robot_bringup faults_scenario.launch.py
```

### Multi-domain mode (same FQN, no warning)

Launch two `/camera_publisher` instances in separate ROS domains via the wrapper launch:

```bash
ros2 launch mixed_robot_bringup faults_scenario.launch.py \
  include_faults:=false enable_multi_domain:=true
```

Or run them in two separate terminals:

```bash
# Terminal 1
ROS_DOMAIN_ID=11 ros2 run mixed_robot_py camera_publisher

# Terminal 2
ROS_DOMAIN_ID=12 ros2 run mixed_robot_py camera_publisher
```

## Static validation (no ROS required)

```bash
python3 -m pytest core/kinevium_core/test/test_fixture_structure.py
```

## Live fault observation

With ROS and the built fixture sourced, `python3 scripts/observe_fixture.py` (run from the
repository root; CI core jobs run it too) launches the fixture on localhost, checks every
declared fault with the `ros2` CLI and writes `fixture-observations.json`.

## Seeded fixture manifest (P0-03, E03)

`fixture_manifest.json` is a canonical, reproducible description of the fixture:
packages, interface and launch file hashes, the nested cross-format launch include
tree, the expected graph, and every deliberate fault with its expected observations.
It is derived from the committed sources plus a seed (default `20261221`) and contains
no timestamps, PIDs or absolute paths, so the same seed always yields byte-identical output.

```bash
# Regenerate (run from the repository root)
PYTHONPATH=core/kinevium_core python3 -m kinevium_core.fixture_manifest \
  --seed 20261221 --output examples/mixed_robot_ws/fixture_manifest.json

# Drift check (exit 1 if the committed file is stale)
PYTHONPATH=core/kinevium_core python3 -m kinevium_core.fixture_manifest \
  --output examples/mixed_robot_ws/fixture_manifest.json --check
```

Any change to a fixture source file or `expected_observations.yaml` requires regenerating
the manifest; `core/kinevium_core/test/test_fixture_manifest.py` fails on drift.
