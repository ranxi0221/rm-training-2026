"""PnPSolver 与 K 缩放单元测试"""
import os
import sys
import numpy as np
import cv2

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from pnp.pnp_solver import PnPSolver, scale_K, rotation_to_euler
from board.object_points import TargetBoard


def _make_K(fx=1200, fy=1200, cx=640, cy=480):
    return np.array([[fx, 0, cx], [0, fy, cy], [0, 0, 1]], dtype=np.float64)


def test_scale_K_by_resolution():
    """半分辨率 → fx/fy/cx/cy 减半，畸变不变"""
    K = _make_K()
    Ks = scale_K(K, 1280, 960, 640, 480)
    assert np.allclose(Ks[0, 0], 600)   # fx
    assert np.allclose(Ks[1, 1], 600)   # fy
    assert np.allclose(Ks[0, 2], 320)   # cx
    assert np.allclose(Ks[1, 2], 240)   # cy


def test_scale_K_identity_when_same_resolution():
    K = _make_K()
    Ks = scale_K(K, 1280, 960, 1280, 960)
    assert np.allclose(K, Ks)


def test_pnp_recovers_known_pose():
    """已知位姿投影出 2D 点，PnP 应能还原出接近的平移"""
    board = TargetBoard(frame_w=15.0, frame_h=15.0)
    p3 = np.vstack([board.frame_points, board.circle_points]).astype(np.float32)

    K = _make_K()
    D = np.zeros(5)
    # 目标板放在相机正前方 0.5m
    rvec_gt = np.array([0.1, -0.05, 0.02], dtype=np.float64)
    tvec_gt = np.array([0.02, -0.03, 0.5], dtype=np.float64)
    p2, _ = cv2.projectPoints(p3, rvec_gt, tvec_gt, K, D)
    p2 = p2.reshape(-1, 2).astype(np.float32)

    solver = PnPSolver(K, D)
    pose = solver.solve(p3, p2)
    assert pose.success
    assert np.allclose(pose.tvec, tvec_gt, atol=1e-2)


def test_too_few_points_fails_gracefully():
    solver = PnPSolver(_make_K(), np.zeros(5))
    pose = solver.solve(np.zeros((3, 3), np.float32), np.zeros((3, 2), np.float32))
    assert not pose.success


def test_rotation_to_euler_identity():
    euler = rotation_to_euler(np.eye(3))
    assert np.allclose(euler, [0, 0, 0])
