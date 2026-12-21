cmake_minimum_required(VERSION 3.10)
project(mixed_robot_cpp)

if(NOT CMAKE_CXX_STANDARD)
  set(CMAKE_CXX_STANDARD 17)
endif()
set(CMAKE_CXX_STANDARD_REQUIRED ON)

if(CMAKE_COMPILER_IS_GNUCXX OR CMAKE_CXX_COMPILER_ID MATCHES "Clang")
  add_compile_options(-Wall -Wextra -Wpedantic)
endif()

find_package(ament_cmake REQUIRED)
find_package(rclcpp REQUIRED)
find_package(rclcpp_components REQUIRED)
find_package(rclcpp_lifecycle REQUIRED)
find_package(std_msgs REQUIRED)
find_package(mixed_robot_interfaces REQUIRED)

add_executable(driver_node src/driver_node.cpp)
ament_target_dependencies(driver_node
  rclcpp
  std_msgs
  mixed_robot_interfaces
)

add_library(filter_component SHARED src/filter_component.cpp)
target_include_directories(filter_component PUBLIC
  $<BUILD_INTERFACE:${CMAKE_CURRENT_SOURCE_DIR}/include>
  $<INSTALL_INTERFACE:include>
)
ament_target_dependencies(filter_component
  rclcpp
  rclcpp_components
  mixed_robot_interfaces
)
rclcpp_components_register_nodes(filter_component "mixed_robot_cpp::FilterComponent")

add_executable(motor_lifecycle_node src/motor_lifecycle_node.cpp)
ament_target_dependencies(motor_lifecycle_node
  rclcpp
  rclcpp_lifecycle
  std_msgs
)

install(TARGETS
  driver_node
  motor_lifecycle_node
  DESTINATION lib/${PROJECT_NAME}
)

install(TARGETS filter_component
  ARCHIVE DESTINATION lib
  LIBRARY DESTINATION lib
  RUNTIME DESTINATION bin
)

install(DIRECTORY include/
  DESTINATION include
)

ament_export_include_directories(include)
ament_export_libraries(filter_component)

ament_package()
