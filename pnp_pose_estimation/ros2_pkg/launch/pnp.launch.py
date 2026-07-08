"""
PnP 位姿解算 launch 文件

用法:
    ros2 launch pnp_pose_estimation pnp.launch.py

    # 指定相机类型:
    ros2 launch pnp_pose_estimation pnp.launch.py camera:=hik

    # 查看调试图像:
    ros2 run rqt_image_view rqt_image_view /pnp/debug_image

话题:
    输入:  /image_raw       (来自相机节点)
    输出:  /pnp/pose         (geometry_msgs/PoseStamped)
           /pnp/result_text   (std_msgs/String)
           /pnp/debug_image   (sensor_msgs/Image)
"""

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.conditions import LaunchConfigurationEquals
from launch.substitutions import LaunchConfiguration, TextSubstitution
from launch_ros.actions import Node


def generate_launch_description():
    camera_arg = DeclareLaunchArgument(
        "camera", default_value="mind",
        description="相机类型: mind (迈德威视) | hik (海康)，两者都发布 /image_raw",
    )

    # 迈德威视相机节点 (camera:=mind 时启动)
    mind_camera = Node(
        package="mindvision_camera",
        executable="mindvision_camera_node",
        name="mindvision_camera_node",
        output="screen",
        condition=LaunchConfigurationEquals("camera", "mind"),
    )

    # 海康相机节点 (camera:=hik 时启动)
    hik_camera = Node(
        package="pnp_pose_estimation",
        executable="hik_camera_node",
        name="hik_camera_node",
        output="screen",
        condition=LaunchConfigurationEquals("camera", "hik"),
    )

    # PnP 位姿解算节点 (始终启动，订阅 /image_raw)。
    # 按相机自动选用对应标定文件：camera_<mind|hik>.yaml。
    pnp_node = Node(
        package="pnp_pose_estimation",
        executable="pnp_node",
        name="pnp_node",
        output="screen",
        parameters=[{
            "camera_topic": "/image_raw",
            "publish_debug": True,
            "camera_config": [TextSubstitution(text="camera_"),
                              LaunchConfiguration("camera"),
                              TextSubstitution(text=".yaml")],
        }],
    )

    return LaunchDescription([
        camera_arg,
        mind_camera,
        hik_camera,
        pnp_node,
    ])
