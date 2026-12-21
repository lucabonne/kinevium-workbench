from __future__ import annotations

from setuptools import find_packages, setup

package_name = "mixed_robot_py"

setup(
    name=package_name,
    version="0.1.0",
    packages=find_packages(exclude=["test"]),
    data_files=[
        ("share/ament_index/resource_index/packages", ["resource/" + package_name]),
        ("share/" + package_name, ["package.xml"]),
    ],
    install_requires=["setuptools"],
    zip_safe=True,
    maintainer="Luca Bonetti",
    maintainer_email="luca.bonne99@gmail.com",
    description="Python rclpy nodes for the mixed_robot_ws fixture.",
    license="MIT",
    entry_points={
        "console_scripts": [
            "camera_publisher = mixed_robot_py.camera_publisher:main",
            "object_detector = mixed_robot_py.object_detector:main",
            "fault_injector = mixed_robot_py.fault_injector:main",
        ],
    },
)
