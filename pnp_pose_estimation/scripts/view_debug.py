#!/usr/bin/env python3
"""
轻量调试图查看器 —— 替代 rqt_image_view

订阅 /pnp/debug_image (sensor_msgs/Image) 并用 OpenCV 窗口显示，
不依赖 rqt / PyQt，避开 Qt xcb 插件问题。

用法:
    source install/setup.bash
    python3 scripts/view_debug.py                 # 看 /pnp/debug_image
    python3 scripts/view_debug.py --topic /image_raw   # 看别的图像话题

按键: q / ESC 退出
"""

import argparse
import cv2
import rclpy
from rclpy.node import Node
from sensor_msgs.msg import Image
from cv_bridge import CvBridge


class Viewer(Node):
    def __init__(self, topic):
        super().__init__("debug_viewer")
        self.bridge = CvBridge()
        self.sub = self.create_subscription(Image, topic, self.cb, 10)
        self.get_logger().info(f"订阅 {topic}，等待图像... (窗口按 q 退出)")

    def cb(self, msg):
        try:
            img = self.bridge.imgmsg_to_cv2(msg, "bgr8")
        except Exception as e:
            self.get_logger().warn(f"转换失败: {e}")
            return
        cv2.imshow("debug", img)
        if (cv2.waitKey(1) & 0xFF) in (ord("q"), 27):
            rclpy.shutdown()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--topic", default="/pnp/debug_image")
    args = ap.parse_args()

    rclpy.init()
    node = Viewer(args.topic)
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        cv2.destroyAllWindows()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    main()
