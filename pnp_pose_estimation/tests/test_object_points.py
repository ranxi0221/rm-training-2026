"""TargetBoard 3D 模型单元测试"""
import os
import sys
import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from board.object_points import TargetBoard


def test_frame_is_square_15cm():
    """15×15cm 方框 → 四角构成边长 0.15m 的正方形"""
    board = TargetBoard(frame_w=15.0, frame_h=15.0)
    fp = board.frame_points
    assert fp.shape == (4, 3)
    # 顺序 [左上, 右上, 右下, 左下]
    assert np.allclose(fp[0], [0, 0, 0])
    assert np.allclose(fp[1], [0.15, 0, 0])
    assert np.allclose(fp[2], [0.15, 0.15, 0])
    assert np.allclose(fp[3], [0, 0.15, 0])


def test_cm_to_m_conversion():
    board = TargetBoard(frame_w=15.0, frame_h=15.0)
    assert abs(board.frame_w - 0.15) < 1e-9
    assert abs(board.frame_h - 0.15) < 1e-9


def test_single_circle_at_center():
    """单圆点应位于方框正中心"""
    board = TargetBoard(frame_w=15.0, frame_h=15.0, rows=1, cols=1)
    cp = board.circle_points
    assert cp.shape == (1, 3)
    assert np.allclose(cp[0], [0.075, 0.075, 0])


def test_match_produces_five_points():
    """4 角 + 1 圆心 → 5 组 2D/3D 对应"""
    board = TargetBoard(frame_w=15.0, frame_h=15.0)
    frame_2d = [(0, 0), (100, 0), (100, 100), (0, 100)]
    circle_2d = [(50, 50)]
    p3, p2 = board.match(frame_2d, circle_2d)
    assert len(p3) == 5
    assert len(p2) == 5
    assert p3.shape == (5, 3)
    assert p2.shape == (5, 2)
