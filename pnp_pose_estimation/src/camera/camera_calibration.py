"""
相机标定模块

用棋盘格照片标定相机内参和畸变系数。
输出: camera_matrix (3×3), dist_coeffs (1×5)

用法:
    python3 -m camera.camera_calibration \
        --image-dir data/test_images \
        --pattern 7 10 \
        --square-size 20 \
        --output configs/camera.yaml
"""

import os, sys, glob, argparse, itertools
import cv2
import numpy as np
import yaml
from dataclasses import dataclass
from typing import List, Optional, Tuple


@dataclass
class CalibrationResult:
    """标定结果"""
    camera_matrix: np.ndarray       # 3×3 内参矩阵
    dist_coeffs: np.ndarray         # (5,) 畸变系数 [k1,k2,p1,p2,k3]
    image_size: Tuple[int, int]     # (width, height)
    rms: float                      # 重投影误差(RMS)
    per_view_errors: List[float]    # 每张图的重投影误差


class CameraCalibrator:
    """棋盘格相机标定器"""

    def __init__(
        self,
        pattern_size: Tuple[int, int] = (7, 10),  # 内角点数 (cols, rows)
        square_size: float = 20.0,                 # 格子边长 (mm)
    ):
        """
        参数:
            pattern_size: 棋盘格内角点数 (列数, 行数)
            square_size:  每个格子的边长 (mm)
        """
        self.pattern_size = pattern_size
        self.square_size = square_size

    # ----------------------------------------------------------
    # 标定主流程
    # ----------------------------------------------------------

    def calibrate(
        self,
        image_paths: List[str],
        show_progress: bool = False,
    ) -> Optional[CalibrationResult]:
        """
        从一组棋盘格图像中标定相机。

        返回 CalibrationResult，如果标定失败则返回 None。
        """
        # 准备 3D 点（棋盘格物理坐标，z=0）
        objp = np.zeros((self.pattern_size[0] * self.pattern_size[1], 3), np.float32)
        objp[:, :2] = np.mgrid[
            0 : self.pattern_size[0],
            0 : self.pattern_size[1],
        ].T.reshape(-1, 2)
        objp *= self.square_size

        obj_points = []   # 3D
        img_points = []   # 2D
        image_size = None
        used_images = []

        criteria = (
            cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER,
            30,
            0.001,
        )

        for path in image_paths:
            img = cv2.imread(path)
            if img is None:
                print(f"  [跳过] 无法读取: {path}")
                continue

            gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            if image_size is None:
                image_size = (gray.shape[1], gray.shape[0])

            # 找棋盘格角点
            found, corners = cv2.findChessboardCorners(
                gray, self.pattern_size, None
            )

            if not found:
                print(f"  [跳过] 未检测到棋盘格: {os.path.basename(path)}")
                continue

            # 亚像素精化
            corners_sub = cv2.cornerSubPix(
                gray, corners, (11, 11), (-1, -1), criteria
            )

            obj_points.append(objp)
            img_points.append(corners_sub)
            used_images.append(path)

            if show_progress:
                vis = cv2.drawChessboardCorners(
                    img.copy(), self.pattern_size, corners_sub, found
                )
                cv2.imshow("Calibration", vis)
                cv2.waitKey(200)

        if show_progress:
            cv2.destroyAllWindows()

        if len(obj_points) < 3:
            print(f"  [失败] 有效图片不足 ({len(obj_points)} 张)，至少需要 3 张")
            return None

        # === 标定 ===
        print(f"  使用 {len(obj_points)} 张有效图片进行标定...")
        rms, K, D, rvecs, tvecs = cv2.calibrateCamera(
            obj_points, img_points, image_size, None, None
        )

        # 每张图的重投影误差
        per_view = []
        for i in range(len(obj_points)):
            projected, _ = cv2.projectPoints(
                obj_points[i], rvecs[i], tvecs[i], K, D
            )
            error = cv2.norm(img_points[i], projected, cv2.NORM_L2) / len(projected)
            per_view.append(error)

        result = CalibrationResult(
            camera_matrix=K,
            dist_coeffs=D,
            image_size=image_size,
            rms=rms,
            per_view_errors=per_view,
        )

        self._print_result(result, used_images)
        return result

    # ----------------------------------------------------------
    # 保存 / 加载
    # ----------------------------------------------------------

    @staticmethod
    def save_yaml(result: CalibrationResult, path: str):
        """将标定结果保存为 YAML 文件"""
        K = result.camera_matrix
        D = result.dist_coeffs.ravel()
        data = {
            "image_width": int(result.image_size[0]),
            "image_height": int(result.image_size[1]),
            "camera_matrix": {
                "rows": 3, "cols": 3, "data": K.flatten().tolist(),
            },
            "distortion_coefficients": {
                "rows": 1, "cols": len(D), "data": D.tolist(),
            },
            "rms_error": float(result.rms),
            "per_view_errors": [float(e) for e in result.per_view_errors],
        }
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "w") as f:
            yaml.dump(data, f, default_flow_style=False, allow_unicode=True)
        print(f"  标定结果已保存: {path}")

    @staticmethod
    def load_yaml(path: str) -> Optional[CalibrationResult]:
        """从 YAML 文件加载标定结果"""
        with open(path, "r") as f:
            data = yaml.safe_load(f)
        K = np.array(data["camera_matrix"]["data"]).reshape(3, 3)
        D = np.array(data["distortion_coefficients"]["data"]).reshape(-1)
        return CalibrationResult(
            camera_matrix=K,
            dist_coeffs=D,
            image_size=(data["image_width"], data["image_height"]),
            rms=float(data["rms_error"]),
            per_view_errors=data.get("per_view_errors", []),
        )

    # ----------------------------------------------------------
    # 输出
    # ----------------------------------------------------------

    @staticmethod
    def _print_result(result: CalibrationResult, used_images: List[str]):
        K = result.camera_matrix
        D = result.dist_coeffs.ravel()
        print(f"\n{'='*50}")
        print(f"标定完成")
        print(f"{'='*50}")
        print(f"  有效图片: {len(used_images)} 张")
        print(f"  图像尺寸: {result.image_size[0]}×{result.image_size[1]}")
        print(f"  重投影误差 (RMS): {result.rms:.4f} px")
        print(f"\n  内参矩阵 K:")
        print(f"    fx={K[0,0]:.2f}  fy={K[1,1]:.2f}")
        print(f"    cx={K[0,2]:.2f}  cy={K[1,2]:.2f}")
        print(f"\n  畸变系数 D (k1,k2,p1,p2,k3):")
        print(f"    {D[0]:.5f}  {D[1]:.5f}  {D[2]:.5f}  {D[3]:.5f}  {D[4]:.5f}")
        print(f"{'='*50}")

        if result.per_view_errors:
            print(f"\n  每张图误差:")
            for path, err in zip(used_images, result.per_view_errors):
                flag = " ⚠️" if err > result.rms * 2 else ""
                print(f"    {os.path.basename(path)}: {err:.4f} px{flag}")


# ============================================================
# CLI
# ============================================================

def main():
    parser = argparse.ArgumentParser(description="相机标定")
    parser.add_argument("--image-dir", required=True, help="棋盘格图片目录")
    parser.add_argument("--pattern", type=int, nargs=2, default=[7, 10],
                        help="内角点数 (cols rows), 如: --pattern 7 10")
    parser.add_argument("--square-size", type=float, default=20.0,
                        help="棋盘格格子边长 (mm)")
    parser.add_argument("--output", default="configs/camera.yaml",
                        help="输出 YAML 文件路径")
    parser.add_argument("--show", action="store_true",
                        help="显示每张图的角点检测结果")
    args = parser.parse_args()

    image_paths = sorted(glob.glob(os.path.join(args.image_dir, "*.*")))
    # 只保留图片
    image_paths = [p for p in image_paths
                   if p.lower().endswith((".jpg", ".jpeg", ".png", ".bmp"))]

    if not image_paths:
        print(f"[错误] {args.image_dir} 中没有找到图片")
        sys.exit(1)

    print(f"找到 {len(image_paths)} 张图片")
    print(f"棋盘格内角点: {args.pattern[0]}×{args.pattern[1]}")
    print(f"格子边长: {args.square_size} mm\n")

    calibrator = CameraCalibrator(
        pattern_size=tuple(args.pattern),
        square_size=args.square_size,
    )
    result = calibrator.calibrate(image_paths, show_progress=args.show)

    if result is None:
        print("\n[失败] 标定未成功")
        sys.exit(1)

    calibrator.save_yaml(result, args.output)


if __name__ == "__main__":
    main()
