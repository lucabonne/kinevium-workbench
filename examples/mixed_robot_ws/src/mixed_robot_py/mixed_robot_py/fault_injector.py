"""Deliberate fault injector node for the mixed_robot_ws fixture."""

from __future__ import annotations

import rclpy
from rclpy.node import Node
from rclpy.qos import HistoryPolicy, QoSProfile, ReliabilityPolicy
from std_msgs.msg import Int32

_VALID_MODES = frozenset({"type_mismatch", "exit_after", "duplicate_name", "none"})


class FaultInjector(Node):
    """Emits a single configurable runtime fault for health-check testing."""

    def __init__(self) -> None:
        super().__init__("fault_injector")
        self.declare_parameter("fault_mode", "none")
        self.declare_parameter("exit_after_s", 30.0)
        self.declare_parameter("diagnostics_topic", "/diagnostics_bus")

        self.fault_mode = str(self.get_parameter("fault_mode").value).strip().lower()
        self.exit_after_s = float(self.get_parameter("exit_after_s").value)
        self.diagnostics_topic = str(self.get_parameter("diagnostics_topic").value)
        self.should_exit = False
        self.exit_code = 0

        self._publisher = None
        self._timer = None

        if self.fault_mode not in _VALID_MODES:
            allowed = ", ".join(sorted(_VALID_MODES))
            raise ValueError(f"fault_mode must be one of ({allowed}), got {self.fault_mode!r}")

        if self.fault_mode == "type_mismatch":
            self._configure_type_mismatch()
        elif self.fault_mode == "exit_after":
            self._configure_exit_after()
        elif self.fault_mode == "duplicate_name":
            self._configure_duplicate_name()
        else:
            self.get_logger().info("fault_injector started in idle mode (fault_mode=none)")

    def _configure_type_mismatch(self) -> None:
        qos = QoSProfile(
            history=HistoryPolicy.KEEP_LAST,
            depth=10,
            reliability=ReliabilityPolicy.RELIABLE,
        )
        self._counter = 0
        self._publisher = self.create_publisher(Int32, self.diagnostics_topic, qos)
        self._timer = self.create_timer(1.0, self._publish_int_diagnostic)
        self.get_logger().warning(
            f"Fault mode type_mismatch: publishing std_msgs/msg/Int32 on {self.diagnostics_topic} "
            "(conflicts with driver_node std_msgs/msg/String)"
        )

    def _publish_int_diagnostic(self) -> None:
        if self._publisher is None:
            return
        msg = Int32()
        msg.data = self._counter
        self._publisher.publish(msg)
        self._counter += 1

    def _configure_exit_after(self) -> None:
        if self.exit_after_s <= 0.0:
            self.get_logger().error(
                f"Fault mode exit_after: exit_after_s={self.exit_after_s:.2f}s <= 0; "
                "exiting immediately with status 1"
            )
            self.exit_code = 1
            self.should_exit = True
            return

        self.get_logger().warning(
            f"Fault mode exit_after: scheduled non-zero exit after {self.exit_after_s:.2f}s"
        )
        self._timer = self.create_timer(self.exit_after_s, self._trigger_exit)

    def _trigger_exit(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
        self.get_logger().error(
            f"Fault mode exit_after: elapsed {self.exit_after_s:.2f}s; exiting with status 1"
        )
        self.exit_code = 1
        self.should_exit = True

    def _configure_duplicate_name(self) -> None:
        fqn = self.get_fully_qualified_name()
        if self.get_name() != "driver_node":
            self.get_logger().warning(
                "Fault mode duplicate_name expects node rename "
                f"(--ros-args -r __node:=driver_node); current FQN is {fqn}"
            )
        else:
            self.get_logger().warning(
                f"Fault mode duplicate_name active: running with duplicate FQN {fqn}"
            )


def main(args: list[str] | None = None) -> int:
    rclpy.init(args=args)
    node = FaultInjector()
    try:
        while rclpy.ok() and not node.should_exit:
            rclpy.spin_once(node, timeout_sec=0.1)
    except KeyboardInterrupt:
        pass
    finally:
        exit_code = node.exit_code
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
