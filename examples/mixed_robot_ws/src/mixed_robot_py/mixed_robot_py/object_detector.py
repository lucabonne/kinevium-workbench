"""Synthetic object detector node for the mixed_robot_ws fixture."""

from __future__ import annotations

import rclpy
from mixed_robot_interfaces.msg import Detection, DetectionArray, SensorFrame
from rclpy.node import Node
from rclpy.qos import HistoryPolicy, QoSProfile, ReliabilityPolicy


class ObjectDetector(Node):
    """Subscribes to /camera/frame (RELIABLE) and publishes /detections."""

    def __init__(self) -> None:
        super().__init__("object_detector")
        self.declare_parameter("detection_label", "obstacle")
        self.declare_parameter("default_confidence", 0.9)

        self._detection_label = str(self.get_parameter("detection_label").value)
        self._default_confidence = float(self.get_parameter("default_confidence").value)

        reliable_qos = QoSProfile(
            history=HistoryPolicy.KEEP_LAST,
            depth=10,
            reliability=ReliabilityPolicy.RELIABLE,
        )
        self._subscription = self.create_subscription(
            SensorFrame,
            "/camera/frame",
            self._on_frame,
            reliable_qos,
        )
        self._publisher = self.create_publisher(DetectionArray, "/detections", reliable_qos)
        self.get_logger().info(
            "object_detector started: /camera/frame (RELIABLE) -> /detections (RELIABLE)"
        )

    def _on_frame(self, frame: SensorFrame) -> None:
        detection = Detection()
        detection.label = self._detection_label
        detection.confidence = self._default_confidence
        detection.bbox = [10.0, 20.0, 50.0, 60.0]

        output = DetectionArray()
        output.frame = frame
        output.detections = [detection]
        self._publisher.publish(output)


def main(args: list[str] | None = None) -> None:
    rclpy.init(args=args)
    node = ObjectDetector()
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
