#!/usr/bin/env python3
"""
第1步：纯 OpenCV 目标板特征检测（不用 ROS，不用相机 SDK）

用法:
    python3 scripts/step1_detect.py <图片路径> [--method blob|contour]

示例:
    # 默认 blob 方法
    python3 scripts/step1_detect.py data/test_images/圆点1.jpg

    # 切换到 contour 方法
    python3 scripts/step1_detect.py data/test_images/圆点1.jpg --method contour

功能:
    1. 检测外框四角（红色）+ 黑色圆心（绿色）
    2. 终端打印像素坐标
    3. 保存结果图 + 显示窗口
"""

import sys, os, argparse

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC_DIR = os.path.join(PROJECT_ROOT, "src")
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

import cv2
from detection.feature_detector import FeatureDetector


def main():
    parser = argparse.ArgumentParser(description="Step 1: 目标板特征检测")
    parser.add_argument("image", help="图片路径")
    parser.add_argument("--method", choices=["blob", "contour"], default="contour",
                        help="检测方法 (default: blob)")
    parser.add_argument("--frame-thresh", type=int, default=100,
                        help="外框二值化阈值 (default: 100)")
    parser.add_argument("--blob-min-area", type=float, default=10,
                        help="Blob最小面积 (default: 10)")
    parser.add_argument("--blob-max-area", type=float, default=50000,
                        help="Blob最大面积 (default: 50000)")
    parser.add_argument("--blob-circ", type=float, default=0.60,
                        help="Blob最小圆形度 (default: 0.60)")
    args = parser.parse_args()

    if not os.path.exists(args.image):
        print(f"[错误] 文件不存在: {args.image}")
        sys.exit(1)

    image = cv2.imread(args.image)
    if image is None:
        print(f"[错误] 无法读取: {args.image}")
        sys.exit(1)

    print(f"[图片] {args.image}  {image.shape[1]}×{image.shape[0]}")
    print(f"[方法] {args.method}")

    detector = FeatureDetector(
        method=args.method,
        frame_threshold=args.frame_thresh,
        blob_min_area=args.blob_min_area,
        blob_max_area=args.blob_max_area,
        blob_min_circularity=args.blob_circ,
    )
    result = detector.detect(image)

    # === 终端输出 ===
    print(f"\n{'='*50}")
    print(f"外框: {'OK' if result.frame_found else '未检测到'}")
    if result.frame_found:
        for label, pt in zip(["TL", "TR", "BR", "BL"], result.frame_corners):
            print(f"  {label}: ({pt[0]:.1f}, {pt[1]:.1f})")

    print(f"\n圆心: {result.circles_found} 个")
    for i, (cx, cy) in enumerate(result.circle_centers):
        r_str = ""
        if i < len(result.circle_radii):
            r_str = f"  r={result.circle_radii[i]:.1f}"
        print(f"  [{i:2d}] ({cx:.1f}, {cy:.1f}){r_str}")
    print(f"{'='*50}\n")

    # === 可视化 ===
    vis = detector.draw(image, result)
    out_path = os.path.splitext(args.image)[0] + "_detected.jpg"
    cv2.imwrite(out_path, vis)
    print(f"[保存] {out_path}")

    # 无 GUI 环境时跳过显示
    try:
        cv2.imshow("Step 1 - Detection", vis)
        print("[提示] 按任意键关闭...")
        cv2.waitKey(0)
        cv2.destroyAllWindows()
    except Exception:
        print("[提示] 无 GUI 环境，直接查看保存的图片")


if __name__ == "__main__":
    main()
