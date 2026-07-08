#!/usr/bin/env python3
"""
第5步：实时相机 + 目标板检测 + PnP 位姿输出

用法:
    python3 scripts/step5_realtime.py                  # 默认相机 0
    python3 scripts/step5_realtime.py --camera 1       # 指定相机编号
    python3 scripts/step5_realtime.py --no-undistort   # 不去畸变

按键:
    q/ESC → 退出
    s    → 保存当前帧
"""

import sys, os, argparse, time
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(PROJECT_ROOT, "src"))

import cv2
import numpy as np
import yaml
from detection.feature_detector import FeatureDetector
from board.object_points import TargetBoard
from pnp.pnp_solver import PnPSolver, scale_K, rotation_to_euler
from pnp.pose_filter import PoseFilter
from camera.camera_capture import create_camera, undistort_image


def load_configs():
    with open(os.path.join(PROJECT_ROOT, "configs/camera.yaml")) as f:
        d = yaml.safe_load(f)
    K = np.array(d["camera_matrix"]["data"]).reshape(3, 3)
    D = np.array(d["distortion_coefficients"]["data"]).reshape(-1)
    calib_w = int(d.get("image_width", 0))
    calib_h = int(d.get("image_height", 0))

    with open(os.path.join(PROJECT_ROOT, "configs/target_board.yaml")) as f:
        b = yaml.safe_load(f)["board"]
    board = TargetBoard(
        frame_w=b["frame"]["width"], frame_h=b["frame"]["height"],
        rows=b["circles"]["rows"], cols=b["circles"]["cols"],
        spacing=b["circles"].get("spacing", 0),
    )
    return K, D, board, calib_w, calib_h


def draw_axes(img, rvec, tvec, K, D, length=0.05):
    axis = np.float32([[0,0,0],[length,0,0],[0,length,0],[0,0,-length]])
    pts, _ = cv2.projectPoints(axis, rvec, tvec, K, D)
    pts = pts.reshape(-1, 2).astype(int)
    cv2.line(img, tuple(pts[0]), tuple(pts[1]), (0,0,255), 2)
    cv2.line(img, tuple(pts[0]), tuple(pts[2]), (0,255,0), 2)
    cv2.line(img, tuple(pts[0]), tuple(pts[3]), (255,0,0), 2)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--camera", type=str, default="cv:0",
                        help="相机: cv:0(默认USB), hik:0(海康), mind:0(迈德威视)")
    args = parser.parse_args()

    print("加载配置...")
    K_calib, D, board, calib_w, calib_h = load_configs()
    solver = PnPSolver(K_calib, D)
    detector = FeatureDetector(method="contour")

    print(f"打开相机: {args.camera}...")
    cam = create_camera(args.camera)
    if not cam.open():
        print("无法打开相机！")
        sys.exit(1)

    print("运行中... 按 q 退出, 按 s 截图\n")
    fps_timer = time.time()
    fps_count = 0
    fps_display = 0

    while True:
        frame = cam.read()
        if frame is None:
            time.sleep(0.01)
            continue

        # 按当前帧分辨率缩放 K（相机实际输出可能与标定分辨率不同）
        h, w = frame.shape[:2]
        if calib_w > 0 and calib_h > 0:
            K = scale_K(K_calib, calib_w, calib_h, w, h)
        else:
            K = K_calib

        # 去畸变
        frame = undistort_image(frame, K, D)

        # 检测
        result = detector.detect(frame)

        # PnP：外框4角即可解算，圆存在时作第5点提精度（非必需）
        if result.frame_found:
            pts_3d, pts_2d = board.match(
                result.frame_corners, result.circle_centers
            )
            pose = solver.solve(pts_3d, pts_2d, K=K)
        else:
            pose = None

        # 可视化
        vis = detector.draw(frame, result)

        if pose and pose.success:
            draw_axes(vis, pose.rvec, pose.tvec, K, D, length=0.05)
            # 位姿文字
            deg = np.degrees(pose.euler)
            lines = [
                f"XYZ: {pose.tvec[0]:.3f} {pose.tvec[1]:.3f} {pose.tvec[2]:.3f} m",
                f"RPY: {deg[0]:.1f} {deg[1]:.1f} {deg[2]:.1f} deg",
                f"Inliers: {pose.num_inliers}",
            ]
            h, w = vis.shape[:2]
            for i, line in enumerate(lines):
                cv2.putText(vis, line, (10, h - 30 + i * 22),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 255), 1)
        else:
            cv2.putText(vis, "NO POSE", (10, vis.shape[0] - 10),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 255), 2)

        # FPS
        fps_count += 1
        if time.time() - fps_timer > 1.0:
            fps_display = fps_count / (time.time() - fps_timer)
            fps_count = 0
            fps_timer = time.time()
        cv2.putText(vis, f"FPS: {fps_display:.0f}", (10, 25),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 0), 2)

        cv2.imshow("PnP Realtime", vis)
        key = cv2.waitKey(1) & 0xFF
        if key == ord("q") or key == 27:
            break
        elif key == ord("s"):
            ts = time.strftime("%Y%m%d_%H%M%S")
            cv2.imwrite(f"capture_{ts}.jpg", frame)
            print(f"已保存: capture_{ts}.jpg")

    cam.close()
    cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
