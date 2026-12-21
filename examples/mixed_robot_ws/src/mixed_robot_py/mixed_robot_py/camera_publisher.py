"""Synthetic camera publisher node for the mixed_robot_ws fixture."""

from __future__ import annotations

import rclpy
from mixed_robot_interfaces.msg import SensorFrame
from rclpy.node import Node
from rclpy.qos import HistoryPolicy, QoSProfile, ReliabilityPolicy

_RELIABILITY_MAP: dict[str, ReliabilityPolicy] = {
    "reliable": ReliabilityPolicy.RELIABLE,
    "best_effort": ReliabilityPolicy.BEST_EFFORT,
}


class CameraPublisher(Node):
    """Publishes synthetic SensorFrame messages on /camera/frame."""

    def __init__(self) -> None:
        super().__init__("camera_publisher")
        self.declare_parameter("frame_rate_hz", 5.0)
        self.declare_parameter("qos_reliability", "reliable")
        self.declare_parameter("sensor_name", "front_camera")
        self.declare_parameter("frame_id", "camera_link")

        frame_rate_hz = float(self.get_parameter("frame_rate_hz").value)
        if frame_rate_hz <= 0.0:
            raise ValueError(f"frame_rate_hz must be positive, got {frame_rate_hz}")

        qos_reliability = str(self.get_parameter("qos_reliability").value).strip().lower()
        if qos_reliability not in _RELIABILITY_MAP:
            allowed = ", ".join(sorted(_RELIABILITY_MAP))
            raise ValueError(f"qos_reliability must be one of ({allowed}), got {qos_reliability!r}")

        self._sensor_name = str(self.get_parameter("sensor_name").value)
        self._frame_id = str(self.get_parameter("frame_id").value)
        self._seq_id = 0

        qos = QoSProfile(
            history=HistoryPolicy.KEEP_LAST,
            depth=10,
            reliability=_RELIABILITY_MAP[qos_reliability],
        )
        self._publisher = self.create_publisher(SensorFrame, "/camera/frame", qos)
        self._timer = self.create_timer(1.0 / frame_rate_hz, self._publish_frame)
        self.get_logger().info(
            f"camera_publisher started on /camera/frame at {frame_rate_hz:.2f} Hz "
            f"(reliability={qos_reliability})"
        )

    def _publish_frame(self) -> None:
        msg = SensorFrame()
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.header.frame_id = self._frame_id
        msg.seq_id = self._seq_id
        msg.sensor_name = self._sensor_name
        msg.status = SensorFrame.STATUS_OK
        msg.valid = True
        msg.calibration = [1.0, 0.0, 0.0, 1.0]
        msg.measurements = [float(self._seq_id), 0.5, 1.0]
        self._publisher.publish(msg)
        self._seq_id += 1


def main(args: list[str] | None = None) -> None:
    rclpy.init(args=args)
    node = CameraPublisher()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    main()
