"""
PnP 位姿解算器

solvePnPRansac + solvePnPRefineLM 两步法:
  1. RANSAC 去外点
  2. LM 优化内点
"""

import cv2
import numpy as np
from dataclasses import dataclass


@dataclass
class PoseResult:
    rvec: np.ndarray       # (3,) 旋转向量
    tvec: np.ndarray       # (3,) 平移向量 (米)
    rmat: np.ndarray       # (3,3) 旋转矩阵
    euler: np.ndarray      # (3,) roll/pitch/yaw (弧度)
    num_inliers: int       # RANSAC 内点数
    success: bool


class PnPSolver:
    def __init__(self, camera_matrix, dist_coeffs):
        self.K = np.asarray(camera_matrix, dtype=np.float32).reshape(3, 3)
        self.D = np.asarray(dist_coeffs, dtype=np.float32).reshape(-1)

    def set_K(self, camera_matrix):
        """更新内参矩阵（用于按实际分辨率缩放后每帧更新）"""
        self.K = np.asarray(camera_matrix, dtype=np.float32).reshape(3, 3)

    def solve(self, pts_3d, pts_2d, K=None):
        """
        pts_3d: (N,3) float32  目标板坐标系 3D 点 (米)
        pts_2d: (N,2) float32  图像像素坐标
        K:      可选 (3,3)     本帧内参；不传则用 self.K
        """
        K = self.K if K is None else np.asarray(K, dtype=np.float32).reshape(3, 3)
        pts_3d = np.asarray(pts_3d, dtype=np.float32).reshape(-1, 3)
        pts_2d = np.asarray(pts_2d, dtype=np.float32).reshape(-1, 2)

        if len(pts_3d) < 4:
            return PoseResult(np.zeros(3), np.zeros(3), np.eye(3),
                              np.zeros(3), 0, False)

        ok, rvec, tvec, inliers = cv2.solvePnPRansac(
            pts_3d, pts_2d, K, self.D,
            iterationsCount=100, reprojectionError=3.0,
            confidence=0.99, flags=cv2.SOLVEPNP_IPPE,
        )

        if not ok or inliers is None or inliers.sum() < 4:
            return PoseResult(np.zeros(3), np.zeros(3), np.eye(3),
                              np.zeros(3), 0, False)

        mask = inliers.ravel().astype(bool)
        rvec, tvec = cv2.solvePnPRefineLM(
            pts_3d[mask], pts_2d[mask], K, self.D, rvec, tvec,
        )

        rmat, _ = cv2.Rodrigues(rvec)
        euler = rotation_to_euler(rmat)

        return PoseResult(rvec.ravel(), tvec.ravel(), rmat, euler,
                          int(mask.sum()), True)


def scale_K(K, calib_w, calib_h, cur_w, cur_h):
    """把标定分辨率下的内参 K 缩放到当前帧分辨率。

    标定 camera.yaml 在 calib_w×calib_h 下做；相机实际输出 cur_w×cur_h 可能不同，
    直接用原 K 会导致距离系统性偏差。fx/cx 按宽度比缩放，fy/cy 按高度比缩放。
    畸变系数与分辨率无关，不缩放。
    """
    K = np.asarray(K, dtype=np.float64).reshape(3, 3).copy()
    if calib_w <= 0 or calib_h <= 0:
        return K
    sw = cur_w / float(calib_w)
    sh = cur_h / float(calib_h)
    K[0, 0] *= sw   # fx
    K[0, 2] *= sw   # cx
    K[1, 1] *= sh   # fy
    K[1, 2] *= sh   # cy
    return K


def rotation_to_euler(R):
    """旋转矩阵 → roll/pitch/yaw (弧度, XYZ 内旋)"""
    sy = np.sqrt(R[0, 0]**2 + R[1, 0]**2)
    if sy > 1e-6:
        roll = np.arctan2(R[2, 1], R[2, 2])
        pitch = np.arctan2(-R[2, 0], sy)
        yaw = np.arctan2(R[1, 0], R[0, 0])
    else:
        roll = np.arctan2(-R[1, 2], R[1, 1])
        pitch = np.arctan2(-R[2, 0], sy)
        yaw = 0.0
    return np.array([roll, pitch, yaw])
