#!/usr/bin/env python3
"""
海康 (HikVision / MVS) 相机 ROS2 节点

复用 src/camera/camera_capture.py 的 HikCamera 采集类，
发布图像到 /image_raw (sensor_msgs/Image, bgr8)，
话题与 mindvision_camera 节点一致，便于在 launch 中切换相机。

依赖:
  /opt/MVS SDK 已安装 (MvCameraControl_class 在 Python 路径中)

参数:
  device_index:  相机序号 (默认 0)
  frame_rate:    发布帧率 Hz (默认 60)
  image_topic:   发布话题 (默认 /image_raw)
"""

import os
import sys

import rclpy
from rclpy.node import Node
from sensor_msgs.msg import Image
from cv_bridge import CvBridge

# 将纯 OpenCV 采集模块加入路径 (兼容 dev 和 install)
_SELF_DIR = os.path.dirname(os.path.abspath(__file__))
_SRC_CANDIDATES = [
    os.path.join(_SELF_DIR, "..", "..", "..", "src"),
    os.path.join(_SELF_DIR, "..", "..", "src"),
    os.path.join(os.path.expanduser("~"), "rm-training-2026",
                 "pnp_pose_estimation", "src"),
]
for _d in _SRC_CANDIDATES:
    if os.path.isdir(_d) and _d not in sys.path:
        sys.path.insert(0, _d)
        break

from camera.camera_capture import HikCamera


class HikCameraNode(Node):
    def __init__(self):
        super().__init__("hik_camera_node")

        self.declare_parameter("device_index", 0)
        self.declare_parameter("frame_rate", 60.0)
        self.declare_parameter("image_topic", "/image_raw")

        device_index = int(self.get_parameter("device_index").value)
        frame_rate = float(self.get_parameter("frame_rate").value)
        image_topic = self.get_parameter("image_topic").value

        self.pub = self.create_publisher(Image, image_topic, 10)
        self.bridge = CvBridge()

        self.cam = HikCamera(device_index=device_index)
        if not self.cam.open():
            self.get_logger().fatal(
                "海康相机打开失败：请确认 /opt/MVS 已安装、相机已连接、无其他程序占用"
            )
            raise RuntimeError("HikCamera open failed")

        period = 1.0 / max(frame_rate, 1.0)
        self.timer = self.create_timer(period, self.grab)
        self.get_logger().info(
            f"✅ 海康相机节点启动，发布话题: {image_topic} @ {frame_rate:.0f}fps"
        )

    def grab(self):
        frame = self.cam.read()
        if frame is None:
            return
        msg = self.bridge.cv2_to_imgmsg(frame, "bgr8")
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.header.frame_id = "camera"
        self.pub.publish(msg)

    def destroy_node(self):
        try:
            self.cam.close()
        except Exception:
            pass
        super().destroy_node()


def main(args=None):
    rclpy.init(args=args)
    node = None
    try:
        node = HikCameraNode()
        rclpy.spin(node)
    except (KeyboardInterrupt, RuntimeError):
        pass
    finally:
        if node is not None:
            node.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    main()
