"""
位姿平滑与掉帧保持

- EMA 指数滑动平均：抑制逐帧抖动（tvec 直接平滑，rvec 也平滑）
- hold：检测短暂失败时，继续沿用上一次有效位姿若干帧，避免画面闪断
"""

import numpy as np


class PoseFilter:
    def __init__(self, alpha: float = 0.5, max_hold: int = 5):
        """
        alpha:    EMA 系数 (0~1)，越大越跟手、越小越平滑。0.5 较均衡。
        max_hold: 检测失败时最多沿用上一次位姿的帧数，超过则判为丢失。
        """
        self.alpha = float(alpha)
        self.max_hold = int(max_hold)
        self._tvec = None
        self._rvec = None
        self._hold = 0

    def reset(self):
        self._tvec = None
        self._rvec = None
        self._hold = 0

    def update(self, tvec, rvec):
        """
        传入本帧的 tvec/rvec（成功）或 None（本帧检测失败）。
        返回 (tvec, rvec, is_fresh)：
          is_fresh=True  本帧有真实检测（可能经过平滑）
          is_fresh=False 本帧沿用历史（hold），或彻底无位姿时返回 (None,None,False)
        """
        if tvec is not None and rvec is not None:
            tvec = np.asarray(tvec, dtype=np.float64).ravel()
            rvec = np.asarray(rvec, dtype=np.float64).ravel()
            if self._tvec is None:
                self._tvec, self._rvec = tvec, rvec
            else:
                a = self.alpha
                self._tvec = a * tvec + (1 - a) * self._tvec
                self._rvec = a * rvec + (1 - a) * self._rvec
            self._hold = 0
            return self._tvec, self._rvec, True

        # 本帧失败：短暂沿用历史
        if self._tvec is not None and self._hold < self.max_hold:
            self._hold += 1
            return self._tvec, self._rvec, False

        # 超过保持上限，判为真正丢失
        self.reset()
        return None, None, False
