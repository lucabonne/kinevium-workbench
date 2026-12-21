cmake_minimum_required(VERSION 3.10)
project(mixed_robot_interfaces)

find_package(ament_cmake REQUIRED)
find_package(rosidl_default_generators REQUIRED)
find_package(std_msgs REQUIRED)

rosidl_generate_interfaces(${PROJECT_NAME}
  "msg/SensorFrame.msg"
  "msg/Detection.msg"
  "msg/DetectionArray.msg"
  "srv/SetMode.srv"
  "action/NavigateTrack.action"
  DEPENDENCIES std_msgs
)

ament_export_dependencies(rosidl_default_runtime)

ament_package()
