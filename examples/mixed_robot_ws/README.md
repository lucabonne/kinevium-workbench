# mixed_robot_ws

Generic mobile-robot example workspace used as the main test fixture (Phase 0 issue). No project-specific robot.

**To contain:**

- Python package: camera publisher and object detector (`rclpy`)
- C++ package: one plain executable, one component (`rclcpp_components`), one lifecycle node
- Custom interface package (`.msg`, `.srv`, `.action`) for decoder tests
- Nested launch files in **Python, XML and YAML**, with at least one include across formats
- Parameter YAML files

**Deliberate faults** (each must be detected by a health check):

| Fault | Expected check |
|---|---|
| Publisher BEST_EFFORT, subscriber RELIABLE | `QOS_INCOMPATIBLE` |
| Two publishers with different types on one topic | `TYPE_MISMATCH` |
| Publisher remapped away at launch | `DECLARED_NOT_LIVE` |
| Node that exits after 30 s | `MISSING_NODE` / `NODE_CRASHED` |
| Static transform to an orphan frame | `TF_ORPHAN` |
| Two nodes with the same FQN | `DUPLICATE_NODE_NAME` |
| Same FQN in two ROS domains | Kept as separate runtime instances, no warning |
