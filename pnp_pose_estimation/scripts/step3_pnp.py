#!/usr/bin/env python3
"""
第3+4步: PnP 位姿解算 (带真实相机内参)

用法:
    python3 scripts/step3_pnp.py data/test_images/圆点1.jpg

输出:
    - rvec (旋转向量), tvec (平移向量, 米)
    - 欧拉角 roll/pitch/yaw (度)
    - 在图像上绘制坐标轴
"""

import sys, os
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(PROJECT_ROOT, "src"))

import cv2
import numpy as np
import yaml
from detection.feature_detector import FeatureDetector
from board.object_points import TargetBoard
from pnp.pnp_solver import PnPSolver


def load_camera(yaml_path):
    with open(yaml_path) as f:
        d = yaml.safe_load(f)
    K = np.array(d["camera_matrix"]["data"]).reshape(3, 3)
    D = np.array(d["distortion_coefficients"]["data"]).reshape(-1)
    return K, D


def load_board(yaml_path):
    with open(yaml_path) as f:
        d = yaml.safe_load(f)
    b = d["board"]
    return TargetBoard(
        frame_w=b["frame"]["width"],
        frame_h=b["frame"]["height"],
        rows=b["circles"]["rows"],
        cols=b["circles"]["cols"],
        spacing=b["circles"]["spacing"],
    )


def draw_axes(img, rvec, tvec, K, D, length=0.05):
    """在图像上画坐标轴: X=红, Y=绿, Z=蓝"""
    axis = np.float32([[0,0,0], [length,0,0], [0,length,0], [0,0,-length]])
    pts, _ = cv2.projectPoints(axis, rvec, tvec, K, D)
    pts = pts.reshape(-1, 2).astype(int)
    o = tuple(pts[0])
    cv2.line(img, o, tuple(pts[1]), (0,0,255), 2)
    cv2.line(img, o, tuple(pts[2]), (0,255,0), 2)
    cv2.line(img, o, tuple(pts[3]), (255,0,0), 2)


def main():
    if len(sys.argv) < 2:
        print("用法: python3 scripts/step3_pnp.py <图片路径>")
        sys.exit(1)

    image_path = sys.argv[1]
    img = cv2.imread(image_path)
    if img is None:
        print(f"无法读取: {image_path}")
        sys.exit(1)

    # 加载标定
    K, D = load_camera(os.path.join(PROJECT_ROOT, "configs/camera.yaml"))
    board = load_board(os.path.join(PROJECT_ROOT, "configs/target_board.yaml"))
    detector = FeatureDetector(method="contour")
    solver = PnPSolver(K, D)

    # 检测
    result = detector.detect(img)

    # 优先外框四角 → PnP 最少只需4点
    expected_circles = board.rows * board.cols
    if result.frame_found:
        # 圆心数量接近预期时才加圆心 (避免棋盘格等干扰)
        ratio = result.circles_found / max(expected_circles, 1)
        use_mode = "frame+circles" if 0.5 < ratio < 2.0 else "frame-only"
    elif result.circles_found >= 4:
        use_mode = "circles-only"
    else:
        print(f"特征点不足: 外框={result.frame_found} 圆心={result.circles_found}")
        sys.exit(1)
    print(f"[模式] {use_mode} (预期{expected_circles}圆心, 检测到{result.circles_found})")

    # 3D-2D 匹配 (frame-only: 只用4个角点; circles-only: 只用圆心; frame+circles: 都用)
    if use_mode == "frame-only":
        pts_3d = board.frame_points
        pts_2d = np.array(result.frame_corners, dtype=np.float32)
    elif use_mode == "circles-only":
        pts_3d = board.circle_points
        pts_2d = np.array(result.circle_centers, dtype=np.float32)
    else:
        pts_3d, pts_2d = board.match(result.frame_corners, result.circle_centers)

    # PnP
    pose = solver.solve(pts_3d, pts_2d)
    if not pose.success:
        print("PnP 失败")
        sys.exit(1)

    # ====== 输出 ======
    print(f"\n{'='*50}")
    print(f"PnP 位姿结果 (模式: {use_mode})")
    print(f"{'='*50}")
    print(f"内点数: {pose.num_inliers} / {len(pts_3d)}")
    print(f"\n旋转向量 rvec:")
    print(f"  [{pose.rvec[0]:.4f}, {pose.rvec[1]:.4f}, {pose.rvec[2]:.4f}]")
    print(f"\n平移向量 tvec (米):")
    print(f"  [{pose.tvec[0]:.4f}, {pose.tvec[1]:.4f}, {pose.tvec[2]:.4f}]")
    print(f"  X={pose.tvec[0]*100:.1f}cm  Y={pose.tvec[1]*100:.1f}cm  Z={pose.tvec[2]*100:.1f}cm")
    print(f"\n欧拉角 (度):")
    euler_deg = np.degrees(pose.euler)
    print(f"  Roll={euler_deg[0]:.1f}°  Pitch={euler_deg[1]:.1f}°  Yaw={euler_deg[2]:.1f}°")
    print(f"{'='*50}")

    # ====== 可视化 ======
    vis = detector.draw(img, result)

    # 画坐标轴
    draw_axes(vis, pose.rvec, pose.tvec, K, D, length=0.05)

    # 画重投影点
    projected, _ = cv2.projectPoints(pts_3d, pose.rvec, pose.tvec, K, D)
    for pt in projected.reshape(-1, 2):
        cv2.circle(vis, tuple(pt.astype(int)), 3, (255, 0, 255), -1)

    # 右下角信息
    info = [
        f"tvec: X={pose.tvec[0]:.3f} Y={pose.tvec[1]:.3f} Z={pose.tvec[2]:.3f} m",
        f"rvec: {pose.rvec[0]:.2f} {pose.rvec[1]:.2f} {pose.rvec[2]:.2f}",
        f"Euler: R={euler_deg[0]:.0f} P={euler_deg[1]:.0f} Y={euler_deg[2]:.0f} deg",
    ]
    h, w = vis.shape[:2]
    for i, line in enumerate(info):
        cv2.putText(vis, line, (10, h - 30 + i * 22),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 0), 1)

    out = os.path.splitext(image_path)[0] + "_pnp.jpg"
    cv2.imwrite(out, vis)
    print(f"\n结果图: {out}")
    cv2.imshow("PnP Result", vis)
    cv2.waitKey(0)
    cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
