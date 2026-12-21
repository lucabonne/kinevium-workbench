#include <algorithm>
#include <chrono>
#include <cstdint>
#include <memory>
#include <string>

#include "rclcpp/rclcpp.hpp"
#include "rclcpp_lifecycle/lifecycle_node.hpp"
#include "std_msgs/msg/string.hpp"

namespace mixed_robot_cpp
{

using CallbackReturn =
  rclcpp_lifecycle::node_interfaces::LifecycleNodeInterface::CallbackReturn;

/// Managed lifecycle node publishing /motor/cmd_status when active.
class MotorLifecycleNode : public rclcpp_lifecycle::LifecycleNode
{
public:
  MotorLifecycleNode()
  : rclcpp_lifecycle::LifecycleNode("motor_lifecycle_node"),
    publish_rate_hz_(1.0),
    motor_id_("left_drive"),
    seq_(0)
  {
    this->declare_parameter<double>("publish_rate_hz", publish_rate_hz_);
    this->declare_parameter<std::string>("motor_id", motor_id_);
    RCLCPP_INFO(this->get_logger(), "motor_lifecycle_node constructed (unconfigured)");
  }

  CallbackReturn on_configure(const rclcpp_lifecycle::State & state) override
  {
    publish_rate_hz_ = this->get_parameter("publish_rate_hz").as_double();
    motor_id_ = this->get_parameter("motor_id").as_string();
    if (publish_rate_hz_ <= 0.0) {
      RCLCPP_WARN(
        this->get_logger(),
        "publish_rate_hz must be positive (got %.2f); defaulting to 1.0 Hz",
        publish_rate_hz_);
      publish_rate_hz_ = 1.0;
    }

    cmd_status_pub_ = this->create_publisher<std_msgs::msg::String>(
      "/motor/cmd_status", rclcpp::QoS(10).reliable());

    const auto period_ms = std::max<int64_t>(
      1, static_cast<int64_t>(1000.0 / publish_rate_hz_));
    timer_ = this->create_wall_timer(
      std::chrono::milliseconds(period_ms),
      [this]() { this->publish_status(); });

    RCLCPP_INFO(
      this->get_logger(),
      "on_configure from %s (motor_id=%s, publish_rate_hz=%.2f)",
      state.label().c_str(),
      motor_id_.c_str(),
      publish_rate_hz_);
    return CallbackReturn::SUCCESS;
  }

  CallbackReturn on_activate(const rclcpp_lifecycle::State & state) override
  {
    if (cmd_status_pub_) {
      cmd_status_pub_->on_activate();
    }
    RCLCPP_INFO(
      this->get_logger(), "on_activate from %s", state.label().c_str());
    return CallbackReturn::SUCCESS;
  }

  CallbackReturn on_deactivate(const rclcpp_lifecycle::State & state) override
  {
    if (cmd_status_pub_) {
      cmd_status_pub_->on_deactivate();
    }
    RCLCPP_INFO(
      this->get_logger(), "on_deactivate from %s", state.label().c_str());
    return CallbackReturn::SUCCESS;
  }

  CallbackReturn on_cleanup(const rclcpp_lifecycle::State & state) override
  {
    timer_.reset();
    cmd_status_pub_.reset();
    seq_ = 0;
    RCLCPP_INFO(
      this->get_logger(), "on_cleanup from %s", state.label().c_str());
    return CallbackReturn::SUCCESS;
  }

  CallbackReturn on_shutdown(const rclcpp_lifecycle::State & state) override
  {
    timer_.reset();
    cmd_status_pub_.reset();
    RCLCPP_INFO(
      this->get_logger(), "on_shutdown from %s", state.label().c_str());
    return CallbackReturn::SUCCESS;
  }

private:
  void publish_status()
  {
    if (!cmd_status_pub_ || !cmd_status_pub_->is_activated()) {
      return;
    }
    std_msgs::msg::String msg;
    msg.data = "motor=" + motor_id_ + " state=active seq=" + std::to_string(seq_++);
    cmd_status_pub_->publish(msg);
  }

  double publish_rate_hz_;
  std::string motor_id_;
  uint64_t seq_;
  rclcpp_lifecycle::LifecyclePublisher<std_msgs::msg::String>::SharedPtr cmd_status_pub_;
  rclcpp::TimerBase::SharedPtr timer_;
};

}  // namespace mixed_robot_cpp

int main(int argc, char * argv[])
{
  rclcpp::init(argc, argv);
  auto node = std::make_shared<mixed_robot_cpp::MotorLifecycleNode>();
  rclcpp::spin(node->get_node_base_interface());
  rclcpp::shutdown();
  return 0;
}
