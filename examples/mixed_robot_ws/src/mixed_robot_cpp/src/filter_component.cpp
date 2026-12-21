#include "mixed_robot_cpp/filter_component.hpp"

#include <memory>

#include "rclcpp_components/register_node_macro.hpp"

namespace mixed_robot_cpp
{

FilterComponent::FilterComponent(const rclcpp::NodeOptions & options)
: rclcpp::Node("filter_component", options)
{
  min_confidence_ = this->declare_parameter<double>("min_confidence", 0.5);

  auto qos = rclcpp::QoS(10).reliable();
  filtered_pub_ = this->create_publisher<mixed_robot_interfaces::msg::DetectionArray>(
    "/detections/filtered", qos);
  detections_sub_ = this->create_subscription<mixed_robot_interfaces::msg::DetectionArray>(
    "/detections",
    qos,
    [this](const mixed_robot_interfaces::msg::DetectionArray::ConstSharedPtr msg) {
      this->on_detections(msg);
    });

  RCLCPP_INFO(
    this->get_logger(),
    "filter_component initialized (min_confidence=%.2f)",
    min_confidence_);
}

void FilterComponent::on_detections(
  const mixed_robot_interfaces::msg::DetectionArray::ConstSharedPtr msg)
{
  mixed_robot_interfaces::msg::DetectionArray filtered;
  filtered.frame = msg->frame;
  for (const auto & det : msg->detections) {
    if (static_cast<double>(det.confidence) >= min_confidence_) {
      filtered.detections.push_back(det);
    }
  }
  filtered_pub_->publish(filtered);
}

}  // namespace mixed_robot_cpp

RCLCPP_COMPONENTS_REGISTER_NODE(mixed_robot_cpp::FilterComponent)
