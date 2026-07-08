#!/usr/bin/env python3
"""
标定图像采集器 —— 从真实相机采集棋盘格图片

订阅相机节点发布的 /image_raw，按键保存当前帧到指定目录，
供 camera.camera_calibration 标定使用。因为直接用相机节点，
mind / hik 通用（先用 launch 或单独 run 把相机节点跑起来）。

用法:
    # 终端1: 先启动相机节点（二选一）
    ros2 launch pnp_pose_estimation pnp.launch.py camera:=mind   # 会连 pnp 一起启动，也行
    #   或只跑相机:  ros2 run mindvision_camera mindvision_camera_node
    #              ros2 run pnp_pose_estimation hik_camera_node

    # 终端2: 采集
    source install/setup.bash
    python3 scripts/capture_calib.py --out data/calib_shots

按键（在图像窗口中）:
    空格 / s  → 保存当前帧
    q / ESC  → 退出

采集建议：棋盘格布满画面不同位置（中心/四角）、不同倾斜角度、
远近都拍，共 15~25 张，避免运动模糊。
"""

import argparse
import os

import cv2
import rclpy
from rclpy.node import Node
from sensor_msgs.msg import Image
from cv_bridge import CvBridge


class CalibCapturer(Node):
    def __init__(self, topic, out_dir):
        super().__init__("calib_capturer")
        self.bridge = CvBridge()
        self.out_dir = out_dir
        os.makedirs(out_dir, exist_ok=True)
        self.count = len([f for f in os.listdir(out_dir)
                          if f.lower().endswith((".jpg", ".png"))])
        self.latest = None
        self.sub = self.create_subscription(Image, topic, self.cb, 10)
        self.get_logger().info(
            f"订阅 {topic} → 保存到 {out_dir}/  (空格保存, q 退出)"
        )

    def cb(self, msg):
        try:
            self.latest = self.bridge.imgmsg_to_cv2(msg, "bgr8")
        except Exception as e:
            self.get_logger().warn(f"转换失败: {e}")

    def loop(self):
        while rclpy.ok():
            rclpy.spin_once(self, timeout_sec=0.02)
            if self.latest is None:
                continue
            vis = self.latest.copy()
            cv2.putText(vis, f"saved: {self.count}  [space]=save [q]=quit",
                        (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 0), 2)
            cv2.imshow("capture_calib", vis)
            key = cv2.waitKey(1) & 0xFF
            if key in (ord("q"), 27):
                break
            if key in (ord(" "), ord("s")):
                path = os.path.join(self.out_dir, f"calib_{self.count:03d}.jpg")
                cv2.imwrite(path, self.latest)
                self.count += 1
                self.get_logger().info(f"已保存 {path}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--topic", default="/image_raw")
    ap.add_argument("--out", default="data/calib_shots")
    args = ap.parse_args()

    rclpy.init()
    node = CalibCapturer(args.topic, args.out)
    try:
        node.loop()
    except KeyboardInterrupt:
        pass
    finally:
        cv2.destroyAllWindows()
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    main()
