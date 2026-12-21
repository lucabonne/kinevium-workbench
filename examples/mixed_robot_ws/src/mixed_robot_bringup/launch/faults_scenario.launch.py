"""Wrapper launch for component container, faults scenario, and multi-domain check.

Multi-domain scenario (same FQN `/camera_publisher` kept separate, NO warning):
    ROS_DOMAIN_ID=11 ros2 run mixed_robot_py camera_publisher
    ROS_DOMAIN_ID=12 ros2 run mixed_robot_py camera_publisher

Or launch both isolated domains together via:
    ros2 launch mixed_robot_bringup faults_scenario.launch.py \\
      include_faults:=false enable_multi_domain:=true
"""

from __future__ import annotations

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription, LogInfo
from launch.conditions import IfCondition
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration, PathJoinSubstitution
from launch_ros.actions import ComposableNodeContainer, Node
from launch_ros.descriptions import ComposableNode
from launch_ros.substitutions import FindPackageShare


def generate_launch_description() -> LaunchDescription:
    bringup_share = FindPackageShare("mixed_robot_bringup")
    include_faults = LaunchConfiguration("include_faults")
    include_component = LaunchConfiguration("include_component")
    enable_multi_domain = LaunchConfiguration("enable_multi_domain")
    exit_after_s = LaunchConfiguration("exit_after_s")
    params_file = LaunchConfiguration("params_file")

    component_container = ComposableNodeContainer(
        condition=IfCondition(include_component),
        name="perception_container",
        namespace="",
        package="rclcpp_components",
        executable="component_container",
        composable_node_descriptions=[
            ComposableNode(
                package="mixed_robot_cpp",
                plugin="mixed_robot_cpp::FilterComponent",
                name="filter_component",
                parameters=[params_file],
            ),
        ],
        output="screen",
    )

    domain_11_camera = Node(
        condition=IfCondition(enable_multi_domain),
        package="mixed_robot_py",
        executable="camera_publisher",
        name="camera_publisher",
        namespace="/",
        output="screen",
        parameters=[params_file],
        additional_env={"ROS_DOMAIN_ID": "11"},
    )

    domain_12_camera = Node(
        condition=IfCondition(enable_multi_domain),
        package="mixed_robot_py",
        executable="camera_publisher",
        name="camera_publisher",
        namespace="/",
        output="screen",
        parameters=[params_file],
        additional_env={"ROS_DOMAIN_ID": "12"},
    )

    return LaunchDescription(
        [
            DeclareLaunchArgument(
                "include_faults",
                default_value="true",
                description="Include robot.launch.py with enable_faults=true.",
            ),
            DeclareLaunchArgument(
                "include_component",
                default_value="true",
                description="Start perception_container loading mixed_robot_cpp::FilterComponent.",
            ),
            DeclareLaunchArgument(
                "enable_multi_domain",
                default_value="false",
                description="Launch /camera_publisher in both ROS_DOMAIN_ID=11 and 12.",
            ),
            DeclareLaunchArgument(
                "exit_after_s",
                default_value="30.0",
                description="Seconds before transient_node exits when faults are enabled.",
            ),
            DeclareLaunchArgument(
                "params_file",
                default_value=PathJoinSubstitution([bringup_share, "config", "robot_params.yaml"]),
                description="Path to shared parameter YAML file.",
            ),
            IncludeLaunchDescription(
                PythonLaunchDescriptionSource(
                    PathJoinSubstitution([bringup_share, "launch", "robot.launch.py"])
                ),
                condition=IfCondition(include_faults),
                launch_arguments={
                    "enable_faults": "true",
                    "exit_after_s": exit_after_s,
                    "params_file": params_file,
                }.items(),
            ),
            component_container,
            LogInfo(
                condition=IfCondition(enable_multi_domain),
                msg=(
                    "Launching /camera_publisher in ROS_DOMAIN_ID=11 and ROS_DOMAIN_ID=12 "
                    "(expected: separate runtime instances, NO DUPLICATE_NODE_NAME warning)."
                ),
            ),
            domain_11_camera,
            domain_12_camera,
        ]
    )
