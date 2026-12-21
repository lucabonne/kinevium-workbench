#include <algorithm>
#include <chrono>
#include <cstdint>
#include <memory>
#include <string>

#include "mixed_robot_interfaces/msg/detection_array.hpp"
#include "mixed_robot_interfaces/srv/set_mode.hpp"
#include "rclcpp/rclcpp.hpp"
#include "std_msgs/msg/string.hpp"

namespace mixed_robot_cpp
{

using DetectionArray = mixed_robot_interfaces::msg::DetectionArray;
using SetMode = mixed_robot_interfaces::srv::SetMode;

/// Plain rclcpp driver node for the mixed_robot_ws fixture.
class DriverNode : public rclcpp::Node
{
public:
  DriverNode()
  : rclcpp::Node("driver_node"),
    current_mode_(SetMode::Request::MODE_IDLE),
    tick_count_(0)
  {
    control_rate_hz_ = this->declare_parameter<double>("control_rate_hz", 2.0);
    robot_frame_ = this->declare_parameter<std::string>("robot_frame", "base_link");

    if (control_rate_hz_ <= 0.0) {
      RCLCPP_WARN(
        this->get_logger(),
        "control_rate_hz must be positive (got %.2f); defaulting to 2.0 Hz",
        control_rate_hz_);
      control_rate_hz_ = 2.0;
    }

    auto qos = rclcpp::QoS(10).reliable();
    diagnostics_pub_ = this->create_publisher<std_msgs::msg::String>("/diagnostics_bus", qos);
    detections_sub_ = this->create_subscription<DetectionArray>(
      "/detections",
      qos,
      [this](const DetectionArray::ConstSharedPtr msg) {
        this->on_detections(msg);
      });
    mode_srv_ = this->create_service<SetMode>(
      "/driver/set_mode",
      [this](
        const std::shared_ptr<SetMode::Request> request,
        std::shared_ptr<SetMode::Response> response) {
        this->handle_set_mode(request, response);
      });

    const auto period_ms = std::max<int64_t>(
      1, static_cast<int64_t>(1000.0 / control_rate_hz_));
    timer_ = this->create_wall_timer(
      std::chrono::milliseconds(period_ms),
      [this]() { this->publish_diagnostics(); });

    RCLCPP_INFO(
      this->get_logger(),
      "driver_node started (control_rate_hz=%.2f, robot_frame=%s)",
      control_rate_hz_,
      robot_frame_.c_str());
  }

private:
  void publish_diagnostics()
  {
    std_msgs::msg::String msg;
    msg.data = "frame=" + robot_frame_ +
      " mode=" + std::to_string(current_mode_) +
      " tick=" + std::to_string(tick_count_++);
    diagnostics_pub_->publish(msg);
  }

  void on_detections(const DetectionArray::ConstSharedPtr msg)
  {
    RCLCPP_DEBUG(
      this->get_logger(),
      "Received %zu detection(s) for seq_id=%u",
      msg->detections.size(),
      static_cast<unsigned int>(msg->frame.seq_id));
  }

  void handle_set_mode(
    const std::shared_ptr<SetMode::Request> request,
    std::shared_ptr<SetMode::Response> response)
  {
    if (request->mode == SetMode::Request::MODE_IDLE ||
      request->mode == SetMode::Request::MODE_ACTIVE)
    {
      current_mode_ = request->mode;
      response->accepted = true;
      response->message = "mode updated to " + std::to_string(current_mode_) +
        " (reason: " + request->reason + ")";
    } else {
      response->accepted = false;
      response->message = "unsupported mode: " + std::to_string(request->mode);
    }
  }

  double control_rate_hz_;
  std::string robot_frame_;
  uint8_t current_mode_;
  uint64_t tick_count_;
  rclcpp::Publisher<std_msgs::msg::String>::SharedPtr diagnostics_pub_;
  rclcpp::Subscription<DetectionArray>::SharedPtr detections_sub_;
  rclcpp::Service<SetMode>::SharedPtr mode_srv_;
  rclcpp::TimerBase::SharedPtr timer_;
};

}  // namespace mixed_robot_cpp

int main(int argc, char * argv[])
{
  rclcpp::init(argc, argv);
  rclcpp::spin(std::make_shared<mixed_robot_cpp::DriverNode>());
  rclcpp::shutdown();
  return 0;
}
