#ifndef MIXED_ROBOT_CPP__FILTER_COMPONENT_HPP_
#define MIXED_ROBOT_CPP__FILTER_COMPONENT_HPP_

#include "mixed_robot_interfaces/msg/detection_array.hpp"
#include "rclcpp/rclcpp.hpp"

namespace mixed_robot_cpp
{

/// Composable node filtering /detections by minimum confidence.
class FilterComponent : public rclcpp::Node
{
public:
  explicit FilterComponent(const rclcpp::NodeOptions & options);

private:
  void on_detections(const mixed_robot_interfaces::msg::DetectionArray::ConstSharedPtr msg);

  double min_confidence_;
  rclcpp::Subscription<mixed_robot_interfaces::msg::DetectionArray>::SharedPtr detections_sub_;
  rclcpp::Publisher<mixed_robot_interfaces::msg::DetectionArray>::SharedPtr filtered_pub_;
};

}  // namespace mixed_robot_cpp

#endif  // MIXED_ROBOT_CPP__FILTER_COMPONENT_HPP_
