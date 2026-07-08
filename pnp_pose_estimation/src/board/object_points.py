"""
目标板 3D 点生成

坐标系定义:
  原点 = 外框左上角
  X → 右, Y → 下, Z → 垂直板面向外 (右手系, z=0)

配置文件中使用的单位是 cm，此类自动转为 米。
"""

import numpy as np
from typing import List, Tuple


class TargetBoard:
    """目标板物理模型

    参数 (来自 target_board.yaml, 单位 cm):
        frame_w, frame_h: 外框总宽/高
        rows, cols:       圆点行列数
        spacing:          圆心间距
    """

    def __init__(
        self,
        frame_w: float = 21.0,
        frame_h: float = 30.0,
        rows: int = 1,
        cols: int = 1,
        spacing: float = 0.0,
    ):
        # cm → m
        self.frame_w = frame_w / 100.0
        self.frame_h = frame_h / 100.0
        self.rows = rows
        self.cols = cols
        self.spacing = spacing / 100.0

    # ==========================================================
    # 外框四角 3D 点 (4×3)
    # ==========================================================

    @property
    def frame_points(self) -> np.ndarray:
        """[左上, 右上, 右下, 左下] (米)"""
        w, h = self.frame_w, self.frame_h
        return np.array([
            [0, 0, 0],
            [w, 0, 0],
            [w, h, 0],
            [0, h, 0],
        ], dtype=np.float32)

    # ==========================================================
    # 圆心 3D 点 (N×3)
    # ==========================================================

    @property
    def circle_points(self) -> np.ndarray:
        """
        所有圆心 (行优先)，居中放置在外框内。
        单圆点 (rows=cols=1): 直接放在外框正中心。
        """
        if self.rows == 1 and self.cols == 1:
            return np.array([
                [self.frame_w / 2, self.frame_h / 2, 0]
            ], dtype=np.float32)

        gw = (self.cols - 1) * self.spacing
        gh = (self.rows - 1) * self.spacing
        ox = (self.frame_w - gw) / 2
        oy = (self.frame_h - gh) / 2

        pts = []
        for r in range(self.rows):
            for c in range(self.cols):
                pts.append([ox + c * self.spacing, oy + r * self.spacing, 0.0])
        return np.array(pts, dtype=np.float32)

    # ==========================================================
    # 2D→3D 匹配
    # ==========================================================

    def match(
        self,
        frame_2d: List[Tuple[float, float]],
        circle_2d: List[Tuple[float, float]],
    ) -> Tuple[np.ndarray, np.ndarray]:
        """
        将检测到的 2D 图像点与 3D 物理点一一对应。

        返回:
            pts_3d: (M,3)  目标板坐标系下的 3D 点 (米)
            pts_2d: (M,2)  图像像素坐标
        """
        pts_3d_list, pts_2d_list = [], []

        # 外框四角
        fp = self.frame_points
        for i, pt in enumerate(frame_2d[:4]):
            pts_3d_list.append(fp[i])
            pts_2d_list.append(pt)

        # 圆心
        cp = self.circle_points
        n = min(len(circle_2d), len(cp))
        for i in range(n):
            pts_3d_list.append(cp[i])
            pts_2d_list.append(circle_2d[i])

        return (
            np.array(pts_3d_list, dtype=np.float32),
            np.array(pts_2d_list, dtype=np.float32),
        )
