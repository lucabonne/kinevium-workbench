"""Top-level Python launch file including XML perception and YAML control launches."""

from __future__ import annotations

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription
from launch.substitutions import LaunchConfiguration, PathJoinSubstitution
from launch_ros.substitutions import FindPackageShare
from launch_xml.launch_description_sources import XMLLaunchDescriptionSource
from launch_yaml.launch_description_sources import YAMLLaunchDescriptionSource


def generate_launch_description() -> LaunchDescription:
    bringup_share = FindPackageShare("mixed_robot_bringup")
    enable_faults = LaunchConfiguration("enable_faults")
    exit_after_s = LaunchConfiguration("exit_after_s")
    params_file = LaunchConfiguration("params_file")

    return LaunchDescription(
        [
            DeclareLaunchArgument(
                "enable_faults",
                default_value="false",
                description="Enable deliberate health-check fault scenarios.",
            ),
            DeclareLaunchArgument(
                "exit_after_s",
                default_value="30.0",
                description="Seconds before transient_node exits when enable_faults is true.",
            ),
            DeclareLaunchArgument(
                "params_file",
                default_value=PathJoinSubstitution([bringup_share, "config", "robot_params.yaml"]),
                description="Path to shared parameter YAML file.",
            ),
            IncludeLaunchDescription(
                XMLLaunchDescriptionSource(
                    PathJoinSubstitution([bringup_share, "launch", "perception.launch.xml"])
                ),
                launch_arguments={
                    "enable_faults": enable_faults,
                    "params_file": params_file,
                }.items(),
            ),
            IncludeLaunchDescription(
                YAMLLaunchDescriptionSource(
                    PathJoinSubstitution([bringup_share, "launch", "control.launch.yaml"])
                ),
                launch_arguments={
                    "enable_faults": enable_faults,
                    "exit_after_s": exit_after_s,
                    "params_file": params_file,
                }.items(),
            ),
        ]
    )
