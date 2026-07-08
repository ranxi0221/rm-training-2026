#!/usr/bin/env python3
"""
PnP 位姿解算 ROS2 节点

订阅:
  /image_raw  (sensor_msgs/Image)  ← 来自 HikVision / MindVision 相机节点

发布:
  /pnp/pose       (geometry_msgs/PoseStamped)  位姿
  /pnp/debug_image (sensor_msgs/Image)          调试图像 (带检测框+坐标轴)
  /pnp/result_text (std_msgs/String)            文本输出 (XYZ, RPY)

参数:
  camera_topic:    输入图像话题 (默认 /image_raw)
  config_dir:      配置文件目录
  publish_debug:   是否发布调试图像 (默认 true)
"""

import os
import sys
import numpy as np
import yaml

import rclpy
from rclpy.node import Node
from sensor_msgs.msg import Image
from geometry_msgs.msg import PoseStamped
from std_msgs.msg import String
from cv_bridge import CvBridge

# 将纯 OpenCV 模块加入路径 (兼容 dev 和 install)
_SELF_DIR = os.path.dirname(os.path.abspath(__file__))
_SRC_CANDIDATES = [
    os.path.join(_SELF_DIR, "..", "..", "..", "src"),          # ros2_pkg/.../ → ../../src
    os.path.join(_SELF_DIR, "..", "..", "src"),                # ros2_pkg/ → ../src
    os.path.join(os.path.expanduser("~"), "rm-training-2026",
                 "pnp_pose_estimation", "src"),                # fallback absolute
]
for _d in _SRC_CANDIDATES:
    if os.path.isdir(_d) and _d not in sys.path:
        sys.path.insert(0, _d)
        break

import cv2
from detection.feature_detector import FeatureDetector
from board.object_points import TargetBoard
from pnp.pnp_solver import PnPSolver, scale_K, rotation_to_euler
from pnp.pose_filter import PoseFilter


def draw_axes(img, rvec, tvec, K, D, length=0.05):
    axis = np.float32([[0,0,0],[length,0,0],[0,length,0],[0,0,-length]])
    pts, _ = cv2.projectPoints(axis, rvec, tvec, K, D)
    pts = pts.reshape(-1, 2).astype(int)
    cv2.line(img, tuple(pts[0]), tuple(pts[1]), (0,0,255), 2)
    cv2.line(img, tuple(pts[0]), tuple(pts[2]), (0,255,0), 2)
    cv2.line(img, tuple(pts[0]), tuple(pts[3]), (255,0,0), 2)


class PnPNode(Node):
    def __init__(self):
        super().__init__("pnp_node")

        # 参数
        self.declare_parameter("camera_topic", "/image_raw")
        self.declare_parameter("config_dir", "")
        self.declare_parameter("publish_debug", True)
        # 标定文件名：按相机切换（camera_mind.yaml / camera_hik.yaml），
        # 缺省 camera.yaml 兼容旧用法
        self.declare_parameter("camera_config", "camera.yaml")

        camera_topic = self.get_parameter("camera_topic").value
        config_dir = self.get_parameter("config_dir").value
        publish_debug = self.get_parameter("publish_debug").value
        camera_config = self.get_parameter("camera_config").value

        # 配置文件路径
        if not config_dir:
            config_dir = os.path.join(
                os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                "..", "..", "configs"
            )
        if not os.path.isdir(config_dir):
            # ROS2 install 路径
            import ament_index_python
            config_dir = os.path.join(
                ament_index_python.get_package_share_directory("pnp_pose_estimation"),
                "config",
            )

        # 加载标定 & 目标板：优先用指定的相机标定文件，缺失则回退 camera.yaml
        cam_yaml = os.path.join(config_dir, camera_config)
        if not os.path.isfile(cam_yaml):
            cam_yaml = os.path.join(config_dir, "camera.yaml")
        self.get_logger().info(f"使用标定文件: {cam_yaml}")
        with open(cam_yaml) as f:
            d = yaml.safe_load(f)
        K = np.array(d["camera_matrix"]["data"]).reshape(3, 3)
        D = np.array(d["distortion_coefficients"]["data"]).reshape(-1)
        # 标定分辨率：用于按实际帧尺寸缩放 K
        self.calib_w = int(d.get("image_width", 0))
        self.calib_h = int(d.get("image_height", 0))
        self.K_calib = K.copy()

        with open(os.path.join(config_dir, "target_board.yaml")) as f:
            b = yaml.safe_load(f)["board"]
        self.board = TargetBoard(
            frame_w=b["frame"]["width"], frame_h=b["frame"]["height"],
            rows=b["circles"]["rows"], cols=b["circles"]["cols"],
            spacing=b["circles"].get("spacing", 0),
        )

        self.detector = FeatureDetector(method="contour")
        self.solver = PnPSolver(K, D)
        # 位姿平滑 + 掉帧保持：抑制抖动，短暂检测失败时沿用上一次结果。
        # 检测已很稳，故用高 alpha(跟手、几乎无滞后) + 小 max_hold(只补极
        # 短暂丢帧，不长时间粘在旧位姿导致坐标轴滞后)。
        self.pose_filter = PoseFilter(alpha=0.8, max_hold=3)
        self.bridge = CvBridge()
        self.publish_debug = publish_debug

        # 订阅 + 发布
        self.sub = self.create_subscription(
            Image, camera_topic, self.callback, 10)
        self.pose_pub = self.create_publisher(PoseStamped, "/pnp/pose", 10)
        self.text_pub = self.create_publisher(String, "/pnp/result_text", 10)
        if publish_debug:
            self.debug_pub = self.create_publisher(Image, "/pnp/debug_image", 10)

        self.get_logger().info(f"PnP 节点启动, 订阅: {camera_topic}")

    def callback(self, msg: Image):
        try:
            frame = self.bridge.imgmsg_to_cv2(msg, "bgr8")
        except Exception:
            return

        # 按当前帧分辨率缩放 K（相机实际输出可能与标定分辨率不同）
        h, w = frame.shape[:2]
        if self.calib_w > 0 and self.calib_h > 0:
            K = scale_K(self.K_calib, self.calib_w, self.calib_h, w, h)
        else:
            K = self.K_calib
        self.solver.set_K(K)

        result = self.detector.detect(frame)

        # 外框4角即可解 PnP；中心圆存在时作为第5点提高精度，但非必需。
        # 这样倾斜/后移/快速移动导致圆暂时丢失时，位姿仍连续输出，不掉。
        if result.frame_found:
            pts_3d, pts_2d = self.board.match(
                result.frame_corners, result.circle_centers)
            pose = self.solver.solve(pts_3d, pts_2d, K=K)
        else:
            pose = None

        # 经滤波器：平滑抖动 + 短暂掉帧沿用上一次位姿
        if pose is not None and pose.success:
            f_tvec, f_rvec, _ = self.pose_filter.update(pose.tvec, pose.rvec)
        else:
            f_tvec, f_rvec, _ = self.pose_filter.update(None, None)

        has_pose = f_tvec is not None
        if has_pose:
            rmat, _ = cv2.Rodrigues(f_rvec)
            deg = np.degrees(rotation_to_euler(rmat))

        # 发布位姿
        if has_pose:
            ps = PoseStamped()
            ps.header.stamp = msg.header.stamp
            ps.header.frame_id = "camera"
            ps.pose.position.x = float(f_tvec[0])
            ps.pose.position.y = float(f_tvec[1])
            ps.pose.position.z = float(f_tvec[2])
            # 旋转向量 → 四元数
            from scipy.spatial.transform import Rotation
            quat = Rotation.from_rotvec(f_rvec).as_quat()  # [x,y,z,w]
            ps.pose.orientation.x = quat[0]
            ps.pose.orientation.y = quat[1]
            ps.pose.orientation.z = quat[2]
            ps.pose.orientation.w = quat[3]
            self.pose_pub.publish(ps)

            # 文本输出
            self.text_pub.publish(String(data=(
                f"XYZ(m): {f_tvec[0]:.3f} {f_tvec[1]:.3f} {f_tvec[2]:.3f} | "
                f"RPY(deg): {deg[0]:.1f} {deg[1]:.1f} {deg[2]:.1f}"
            )))

        # 调试图像
        if self.publish_debug:
            vis = self.detector.draw(frame, result)
            if has_pose:
                draw_axes(vis, f_rvec, f_tvec, K, self.solver.D)
                h, w = vis.shape[:2]
                lines = [
                    f"XYZ: {f_tvec[0]:.3f} {f_tvec[1]:.3f} {f_tvec[2]:.3f} m",
                    f"RPY: {deg[0]:.1f} {deg[1]:.1f} {deg[2]:.1f} deg",
                ]
                for i, line in enumerate(lines):
                    cv2.putText(vis, line, (10, h - 30 + i * 22),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 255), 1)
            debug_msg = self.bridge.cv2_to_imgmsg(vis, "bgr8")
            debug_msg.header.stamp = msg.header.stamp
            self.debug_pub.publish(debug_msg)


def main(args=None):
    rclpy.init(args=args)
    node = PnPNode()
    rclpy.spin(node)
    node.destroy_node()
    rclpy.shutdown()


if __name__ == "__main__":
    main()
