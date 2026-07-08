"""
目标板特征检测器 —— 纯 OpenCV 实现
"""

import cv2
import numpy as np
from dataclasses import dataclass, field
from typing import List, Tuple, Optional, Literal


def _dist(a, b) -> float:
    """两点欧氏距离"""
    return float(np.hypot(a[0] - b[0], a[1] - b[1]))


@dataclass
class DetectionResult:
    frame_corners: List[Tuple[float, float]] = field(default_factory=list)
    circle_centers: List[Tuple[float, float]] = field(default_factory=list)
    circle_radii: List[float] = field(default_factory=list)
    # 拟合椭圆参数 (center(x,y), axes(major,minor), angle_deg)，用于可视化时
    # 贴合倾斜的圆（圆投影成椭圆）。可能为空（拟合失败时回退画圆）。
    circle_ellipses: List[tuple] = field(default_factory=list)

    @property
    def frame_found(self) -> bool:
        return len(self.frame_corners) == 4

    @property
    def circles_found(self) -> int:
        return len(self.circle_centers)


class FeatureDetector:
    def __init__(
        self,
        method: Literal["blob", "contour"] = "contour",
        frame_threshold: int = 100,
        min_frame_area: float = 5000,
        blob_min_area: float = 10,
        blob_max_area: float = 50000,
        blob_min_circularity: float = 0.60,
        blob_min_convexity: float = 0.70,
        contour_min_area: float = 20,
        contour_max_area: float = 3000,
        contour_circularity_min: float = 0.70,
    ):
        self.method = method
        self.frame_threshold = frame_threshold
        self.min_frame_area = min_frame_area
        self.blob_min_area = blob_min_area
        self.blob_max_area = blob_max_area
        self.blob_min_circularity = blob_min_circularity
        self.blob_min_convexity = blob_min_convexity
        self.contour_min_area = contour_min_area
        self.contour_max_area = contour_max_area
        self.contour_circularity_min = contour_circularity_min

        # 时序跟踪：记住上一帧确认的方框中心，用于在多个候选中锁定同一个板，
        # 并在圆暂时丢失时仍沿用外框（4 角足够解 PnP）。
        self._last_center = None   # (cx, cy) 上一帧板中心
        self._lost_count = 0       # 连续未确认帧数
        self._track_max_lost = 8   # 超过则丢弃跟踪，重新用“含圆”全局重锁
        self._last_ellipse = None  # 最近一次圆的拟合椭圆(供可视化贴合倾斜圆)

    # ==========================================================
    # 公共入口
    # ==========================================================

    def detect(self, image: np.ndarray) -> DetectionResult:
        result = DetectionResult()
        if image is None or image.size == 0:
            return result

        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)

        # 1. 检测外框候选（多阈值汇总，按方形度/白度排序）
        squares = self._detect_frame(gray)
        if not squares:
            self._register_miss()
            return result

        # 2. 为每个方框候选算“中心 + 是否含居中圆”。
        #    关键设计：外框4角本身足够解 PnP，圆只是加分项。
        #    - 含圆的方框 = 确认是目标板（第一次锁定用来排除背景长方形）
        #    - 已在跟踪中时，即使圆暂时丢失，也接受靠近上一帧中心的方框
        #      （倾斜大/运动模糊/后移变小导致圆检测失败时，外框仍可用）
        scored = []
        for sq in squares:
            ordered = self._order_corners(sq)
            cx = sum(p[0] for p in ordered) / 4.0
            cy = sum(p[1] for p in ordered) / 4.0
            centers, radii = self._detect_circle_in_frame(gray, ordered)
            has_circle = len(centers) > 0
            scored.append((ordered, (cx, cy), centers, radii, has_circle))

        chosen = None
        if self._last_center is not None:
            tol = self._track_tolerance(scored)
            # 跟踪中优先：离上一帧最近且“含居中圆”的方框（确定是目标板）
            near_circle = [s for s in scored
                           if s[4] and _dist(s[1], self._last_center) <= tol]
            if near_circle:
                near_circle.sort(key=lambda s: _dist(s[1], self._last_center))
                chosen = near_circle[0]
            else:
                # 没有含圆的近邻：只接受“非常靠近”(半容差内)的无圆方框，
                # 覆盖大角度/圆暂丢的情况；但不放太松，避免跳到背景类方形物体。
                near_only = [s for s in scored
                             if _dist(s[1], self._last_center) <= tol * 0.5]
                if near_only:
                    near_only.sort(key=lambda s: _dist(s[1], self._last_center))
                    chosen = near_only[0]

        if chosen is None:
            # 未跟踪 / 跟踪丢失：必须用“含居中圆”的方框重新锁定，排除背景四边形
            with_circle = [s for s in scored if s[4]]
            if with_circle:
                chosen = with_circle[0]

        if chosen is None:
            self._register_miss()
            return result

        ordered, center, centers, radii, _ = chosen
        # 角点亚像素精化：approxPolyDP 给的角是整数像素、较粗糙，直接用于 PnP
        # 会带来 ±数厘米的距离抖动。用 cornerSubPix 把 4 个角精确到小数像素，
        # 从源头减小逐帧抖动、提高 PnP 距离/姿态精度。
        ordered = self._refine_corners(gray, ordered)
        result.frame_corners = ordered
        result.circle_centers = centers
        result.circle_radii = radii
        # 为选中的框重新算一次圆，拿到对应的拟合椭圆（供可视化贴合倾斜圆）
        if centers:
            self._last_ellipse = None
            self._detect_circle_in_frame(gray, ordered)
            if self._last_ellipse is not None:
                result.circle_ellipses = [self._last_ellipse]
        self._last_center = center
        self._lost_count = 0
        return result

    def _track_tolerance(self, scored) -> float:
        """跟踪近邻的最大允许中心位移：取候选框尺寸的一定比例，
        适应快速移动（帧间位移可能较大）。"""
        # 用最大候选框的边长估尺度
        max_span = 0.0
        for ordered, _, _, _, _ in scored:
            xs = [p[0] for p in ordered]; ys = [p[1] for p in ordered]
            max_span = max(max_span, max(xs) - min(xs), max(ys) - min(ys))
        # 允许最多 0.8 个框宽的帧间位移（够覆盖快速移动，又不至于跳到别的物体）
        return max(60.0, max_span * 0.8)

    def _register_miss(self):
        """本帧未确认目标板：累计丢失计数，超阈值则放弃跟踪重新全局搜索。"""
        self._lost_count += 1
        if self._lost_count > self._track_max_lost:
            self._last_center = None
            self._lost_count = 0

    # ==========================================================
    # 外框检测
    # ==========================================================

    def _detect_frame(self, gray: np.ndarray) -> List[Tuple[float, float]]:
        """
        找目标板外框（中间那个黑色方框，实测 15×15cm 正方形）。

        多阈值兜底策略（提高实机稳定性、减少掉帧）：
          1. 先用 Otsu 大津阈值（随光照自适应，多数情况一次成功）
          2. Otsu 找不到时，再扫一组固定阈值（应对反光/光照不均导致 Otsu
             把方框和背景切错的情况），任一阈值找到合格方框即返回。
        - 排除面积 > 90% 全图的（画面边框）
        - 排除紧贴图像边缘的（margin=5px）
        - 优先选内部白度高 + 宽高比接近 1.0（正方形）的
        """
        blurred = cv2.GaussianBlur(gray, (5, 5), 0)

        # 汇总多种二值化下的所有方框候选（上层再挑选/跟踪）
        all_squares = []

        # 1. Otsu 全局自适应阈值（常规光照一次成功）
        _, binary = cv2.threshold(
            blurred, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU
        )
        all_squares.extend(self._find_square(gray, binary))

        # 2. 局部自适应阈值（应对偏暗 / 光照不均：全局阈值切不出黑框，
        #    但局部对比仍在时，黑框边缘依然能被分出来）
        adap = cv2.adaptiveThreshold(
            blurred, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
            cv2.THRESH_BINARY_INV, 51, 8,
        )
        # 形态学闭运算把黑框描粗、连断口，利于 findContours 拿到完整方框
        adap = cv2.morphologyEx(
            adap, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
        all_squares.extend(self._find_square(gray, adap))

        # 3. 暗环境增强：先 CLAHE 局部直方图均衡把暗区对比度拉开。
        #    实测极暗场景（全图均值仅 10~20）下常规阈值全失败，CLAHE 能把
        #    黑框边界重新分出来。用 Otsu + 多个大 block 自适应覆盖不同暗度。
        clahe = cv2.createCLAHE(clipLimit=3.0, tileGridSize=(8, 8))
        enh = cv2.GaussianBlur(clahe.apply(gray), (5, 5), 0)

        # 3a. CLAHE + Otsu（增强后对比拉开，全局 Otsu 常能一次切出黑框）
        _, b_enh = cv2.threshold(
            enh, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
        b_enh = cv2.morphologyEx(
            b_enh, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
        all_squares.extend(self._find_square(gray, b_enh))

        # 3b. CLAHE + 大 block 自适应（应对暗且光照不均）
        for bs in (101, 151):
            adk = cv2.adaptiveThreshold(
                enh, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                cv2.THRESH_BINARY_INV, bs, 10,
            )
            adk = cv2.morphologyEx(
                adk, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
            all_squares.extend(self._find_square(gray, adk))

        # 4. 固定阈值兜底：从暗到亮扫一遍（含更低阈值以覆盖暗环境）
        for th in (40, 70, 100, 130, 160):
            _, binary = cv2.threshold(blurred, th, 255, cv2.THRESH_BINARY_INV)
            all_squares.extend(self._find_square(gray, binary))

        return all_squares

    def _find_square(self, gray, binary) -> List[Tuple[float, float]]:
        """在给定二值图中找目标板黑方框（正方形），返回四角或空列表。"""
        h, w = gray.shape[:2]
        img_area = h * w
        margin = 5
        # 面积下限：取“配置值”与“全图 0.3%”的较小者，让远距离小框也能通过
        area_floor = min(self.min_frame_area, img_area * 0.003)

        contours, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

        candidates = []
        for cnt in contours:
            area = cv2.contourArea(cnt)
            if area < area_floor or area > img_area * 0.90:
                continue
            peri = cv2.arcLength(cnt, True)
            # 多尺度 epsilon：轮廓有噪声时单一 epsilon 会近似成 5/6 边形，
            # 逐个尝试直到得到正好 4 个凸角点。加大档位覆盖大角度透视。
            approx = None
            for eps in (0.02, 0.03, 0.04, 0.05, 0.07, 0.10):
                cand = cv2.approxPolyDP(cnt, eps * peri, True)
                if len(cand) == 4 and cv2.isContourConvex(cand):
                    approx = cand
                    break
            if approx is None:
                # 45°对角时两角靠拢，approxPolyDP 退化成3点(三角形)。
                # 用 minAreaRect 兜底(总给4角)。下游的 whiteness 空心环判据
                # 和"含居中圆"门控能排除实心圆/背景误检。
                rect = cv2.minAreaRect(cnt)
                rw, rh = rect[1]
                rect_area = rw * rh
                if rect_area <= 1e-6:
                    continue
                # 要求轮廓面积/外接矩形面积 > 0.65（空心框环≈0.7~0.85,
                # 实心圆≈π/4=0.785 也通过但会被下游 whiteness 挡掉）
                if area / rect_area < 0.65:
                    continue
                # 宽高比初筛（目标板方框，0.5~2.0 容忍透视）
                asp = min(rw, rh) / max(rw, rh, 1)
                if asp < 0.4:
                    continue
                approx = cv2.boxPoints(rect).reshape(4, 1, 2)

            pts = approx.reshape(4, 2)
            # 排除贴边
            if (pts[:, 0].min() <= margin or pts[:, 1].min() <= margin or
                pts[:, 0].max() >= w - margin or pts[:, 1].max() >= h - margin):
                continue

            x1 = max(0, int(pts[:, 0].min()))
            y1 = max(0, int(pts[:, 1].min()))
            x2 = min(w - 1, int(pts[:, 0].max()))
            y2 = min(h - 1, int(pts[:, 1].max()))
            if x2 <= x1 or y2 <= y1:
                continue

            roi = gray[y1:y2, x1:x2]
            # 关键结构判据：目标板黑框是“空心环”（中间白方块+白纸），包围盒
            # 内部有大片亮区；中心黑圆是“实心块”，内部几乎全暗。
            # 用 ROI 自身的相对阈值（局部 Otsu）判定亮占比，避免暗环境下用固定
            # 灰度阈值(如130)误杀——暗图整体变暗但明暗对比结构仍在。
            roi_th, _ = cv2.threshold(roi, 0, 255,
                                      cv2.THRESH_BINARY + cv2.THRESH_OTSU)
            whiteness = (roi > roi_th).sum() / roi.size
            # 空心框内部亮占比高；实心圆内部亮占比低。阈值 0.30 区分二者。
            if whiteness < 0.30:
                continue

            bw, bh = x2 - x1, y2 - y1
            aspect = bw / max(bh, 1)
            # 目标板黑框是正方形，宽高比应接近 1.0；偏离太多直接排除
            if aspect < 0.6 or aspect > 1.7:
                continue
            aspect_score = 1.0 / (1.0 + abs(aspect - 1.0) * 5)

            corners = [tuple(float(v) for v in pt) for pt in pts]
            score = whiteness * 0.5 + aspect_score * 0.5
            candidates.append((score, area, corners))

        if not candidates:
            return []
        candidates.sort(key=lambda x: (x[0], x[1]), reverse=True)
        # 返回排序后的候选四角列表（供上层挑“框内有居中圆”的那个）
        return [c[2] for c in candidates]

    # ==========================================================
    # 框内圆心检测
    # ==========================================================

    def _detect_circle_in_frame(self, gray, frame_corners):
        """在已知外框内检测唯一中心圆点。

        利用目标板刚性结构做强约束（消除椭圆/边角物体误检）：
        - 圆心必须靠近方框几何中心（圆在板正中，物理保证）
        - 半径符合物理比例：圆直径5cm / 框宽15cm ≈ 0.33，即半径/框宽 ≈ 0.167，
          允许一定范围（0.08~0.30）容忍透视，超出直接排除
        - 圆形度要求 0.70（正圆），不再为倾斜放松——倾斜由中心+比例约束兜住
        - 半径用最小外接圆，完整套住圆点
        - 多阈值（Otsu+固定）取候选，用“最靠中心且比例最合适”打分，稳定不闪
        """
        pts = np.array(frame_corners, dtype=np.float32)
        x1 = max(0, int(pts[:, 0].min()))
        y1 = max(0, int(pts[:, 1].min()))
        x2 = min(gray.shape[1] - 1, int(pts[:, 0].max()))
        y2 = min(gray.shape[0] - 1, int(pts[:, 1].max()))
        if x2 <= x1 + 10 or y2 <= y1 + 10:
            return [], []

        roi = gray[y1:y2, x1:x2]
        roi_h, roi_w = roi.shape
        roi_area = roi_w * roi_h
        frame_w = float(max(roi_w, roi_h))  # 框宽（像素），用于半径比例约束

        # 方框几何中心（ROI 坐标系）——圆心应在此附近
        fp = np.array(frame_corners, dtype=np.float32).copy()
        fp[:, 0] -= x1
        fp[:, 1] -= y1
        fc_x = float(fp[:, 0].mean())
        fc_y = float(fp[:, 1].mean())

        blurred = cv2.GaussianBlur(roi, (5, 5), 0)

        # 收集候选：Otsu 优先，固定阈值兜底（应对反光/阴影）
        binaries = []
        _, b_otsu = cv2.threshold(
            blurred, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU
        )
        binaries.append(b_otsu)
        for th in (50, 80, 110):
            _, b = cv2.threshold(blurred, th, 255, cv2.THRESH_BINARY_INV)
            binaries.append(b)

        # 半径比例约束（相对框宽）
        r_ratio_min, r_ratio_max = 0.08, 0.30
        # 圆心离框中心的最大允许距离（相对框宽）
        center_tol = 0.20 * frame_w

        all_candidates = []
        for binary in binaries:
            # RETR_LIST 取所有层级轮廓：中心黑圆在黑框内的白区里，属于内层，
            # 用 RETR_EXTERNAL 只会拿到最外层的大黑框块，圆会被漏掉。
            cnts, _ = cv2.findContours(
                binary, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
            for cnt in cnts:
                area = cv2.contourArea(cnt)
                if area < max(20, roi_area * 0.005) or area > roi_area * 0.45:
                    continue
                peri = cv2.arcLength(cnt, True)
                if peri < 1e-6:
                    continue
                circ = 4 * np.pi * area / (peri * peri)
                if circ < 0.70:          # 正圆约束
                    continue

                M = cv2.moments(cnt)
                if M["m00"] <= 1e-6:
                    continue
                cx_r = M["m10"] / M["m00"]
                cy_r = M["m01"] / M["m00"]

                # 圆心必须靠近方框几何中心（杀掉边角/背景物体误检）
                d_center = np.sqrt((cx_r - fc_x)**2 + (cy_r - fc_y)**2)
                if d_center > center_tol:
                    continue

                # 半径符合物理比例（杀掉过大/过小的误检）
                (_, _), enc_r = cv2.minEnclosingCircle(cnt)
                r_ratio = enc_r / frame_w
                if not (r_ratio_min <= r_ratio <= r_ratio_max):
                    continue

                # 打分：越圆、越靠中心、比例越接近 0.167 越好
                ratio_score = 1.0 / (1.0 + abs(r_ratio - 0.167) * 10)
                center_score = 1.0 - d_center / center_tol
                score = circ * 0.4 + center_score * 0.4 + ratio_score * 0.2
                all_candidates.append((score, cx_r, cy_r, enc_r, cnt))

        if not all_candidates:
            self._last_ellipse = None
            return [], []

        all_candidates.sort(key=lambda x: x[0], reverse=True)
        best = all_candidates[0]
        center = (best[1] + x1, best[2] + y1)
        radius = best[3]
        best_cnt = best[4]

        # 拟合椭圆用于可视化：圆倾斜后投影成椭圆，画椭圆才能贴合。
        # 圆心仍用质心(PnP 用)，椭圆仅供 draw。轮廓点不足时回退。
        ellipse = None
        if len(best_cnt) >= 5:
            (ex, ey), (ax_a, ax_b), ang = cv2.fitEllipse(best_cnt)
            ellipse = ((ex + x1, ey + y1), (ax_a, ax_b), ang)
        self._last_ellipse = ellipse
        return [center], [radius]

    # ==========================================================
    # 备选：全图轮廓法
    # ==========================================================

    def _detect_circles_contour(self, gray: np.ndarray):
        blurred = cv2.GaussianBlur(gray, (5, 5), 0)
        binary = cv2.adaptiveThreshold(blurred, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                                       cv2.THRESH_BINARY_INV, 31, 5)
        contours, _ = cv2.findContours(binary, cv2.RETR_TREE, cv2.CHAIN_APPROX_SIMPLE)
        centers, radii = [], []
        for cnt in contours:
            area = cv2.contourArea(cnt)
            peri = cv2.arcLength(cnt, True)
            if peri < 1e-6 or not (self.contour_min_area <= area <= self.contour_max_area):
                continue
            circ = 4 * np.pi * area / (peri * peri)
            if circ < self.contour_circularity_min:
                continue
            M = cv2.moments(cnt)
            if M["m00"] > 1e-6:
                centers.append((M["m10"]/M["m00"], M["m01"]/M["m00"]))
                radii.append(np.sqrt(area / np.pi))
        return centers, radii

    # ==========================================================
    # 辅助
    # ==========================================================

    @staticmethod
    def _keep_largest_near_center(centers, radii, img_shape):
        """保留离图像中心最近的圆"""
        if len(centers) <= 1:
            return centers, radii
        cx0, cy0 = img_shape[1] / 2, img_shape[0] / 2
        best = min(range(len(centers)),
                   key=lambda i: (centers[i][0]-cx0)**2 + (centers[i][1]-cy0)**2)
        return [centers[best]], [radii[best]]

    @staticmethod
    def _filter_inside_frame(centers, radii, frame_corners):
        polygon = np.array(frame_corners, dtype=np.float32)
        fc, fr = [], []
        for (cx, cy), r in zip(centers, radii):
            if cv2.pointPolygonTest(polygon, (cx, cy), False) >= 0:
                fc.append((cx, cy)); fr.append(r)
        return fc, fr

    @staticmethod
    def _keep_best_circle(centers, radii, frame_corners):
        if len(centers) <= 1:
            return centers, radii
        cx_f = sum(c[0] for c in frame_corners) / 4
        cy_f = sum(c[1] for c in frame_corners) / 4
        best = min(range(len(centers)),
                   key=lambda i: (centers[i][0]-cx_f)**2 + (centers[i][1]-cy_f)**2)
        return [centers[best]], [radii[best]]

    def _refine_corners(self, gray, corners):
        """对 4 个方框角点做亚像素精化 (cornerSubPix)。

        提高角点定位精度到小数像素，减小 PnP 距离/姿态的逐帧抖动。
        精化失败或异常时原样返回，保证鲁棒。
        """
        try:
            pts = np.array(corners, dtype=np.float32).reshape(-1, 1, 2)
            # 搜索窗口大小按框尺寸自适应，避免小框时窗口跨越到圆/边框内部
            xs = pts[:, 0, 0]; ys = pts[:, 0, 1]
            span = min(xs.max() - xs.min(), ys.max() - ys.min())
            win = int(max(3, min(11, span * 0.03)))
            criteria = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER,
                        30, 0.01)
            refined = cv2.cornerSubPix(gray, pts, (win, win), (-1, -1), criteria)
            out = [tuple(float(v) for v in p[0]) for p in refined]
            # 精化后位置若跳变过大（异常），丢弃精化结果用原值
            for o, c in zip(out, corners):
                if _dist(o, c) > max(5.0, span * 0.05):
                    return corners
            return out
        except cv2.error:
            return corners

    @staticmethod
    def _order_corners(pts):
        pts_arr = np.array(pts)
        s = pts_arr.sum(axis=1)
        tl = tuple(pts_arr[np.argmin(s)])
        br = tuple(pts_arr[np.argmax(s)])
        d = np.diff(pts_arr, axis=1).flatten()
        tr = tuple(pts_arr[np.argmin(d)])
        bl = tuple(pts_arr[np.argmax(d)])
        return [tl, tr, br, bl]

    @staticmethod
    def _sort_by_rows(centers):
        if not centers:
            return []
        arr = np.array(centers)
        idx = np.argsort(arr[:, 1])
        sorted_arr = arr[idx]
        rows, current = [], [sorted_arr[0]]
        for pt in sorted_arr[1:]:
            if pt[1] - current[-1][1] < 20:
                current.append(pt)
            else:
                rows.append(sorted(current, key=lambda p: p[0]))
                current = [pt]
        rows.append(sorted(current, key=lambda p: p[0]))
        result = []
        for row in rows:
            result.extend([tuple(pt) for pt in row])
        return result

    # ==========================================================
    # 可视化
    # ==========================================================

    def draw(self, image: np.ndarray, result: DetectionResult) -> np.ndarray:
        vis = image.copy()
        if result.frame_found:
            corners = result.frame_corners
            for i in range(4):
                p1 = tuple(np.int32(corners[i]))
                p2 = tuple(np.int32(corners[(i + 1) % 4]))
                cv2.line(vis, p1, p2, (0, 0, 255), 2)
            for i, pt in enumerate(corners):
                pi = tuple(np.int32(pt))
                cv2.circle(vis, pi, 6, (0, 0, 255), -1)
                cv2.putText(vis, ["TL", "TR", "BR", "BL"][i],
                            (pi[0]+10, pi[1]-10), cv2.FONT_HERSHEY_SIMPLEX,
                            0.5, (0, 0, 255), 2)

        for i, (cx, cy) in enumerate(result.circle_centers):
            pt = (int(cx), int(cy))
            # 有拟合椭圆就画椭圆（贴合倾斜投影成椭圆的圆），否则回退画圆
            if i < len(result.circle_ellipses) and result.circle_ellipses[i] is not None:
                (ex, ey), (ax_a, ax_b), ang = result.circle_ellipses[i]
                cv2.ellipse(vis, ((int(ex), int(ey)),
                                  (int(ax_a), int(ax_b)), ang),
                            (0, 255, 0), 2)
            else:
                r = 5
                if i < len(result.circle_radii):
                    r = max(3, int(result.circle_radii[i]))
                cv2.circle(vis, pt, r, (0, 255, 0), 2)
            cv2.circle(vis, pt, 3, (0, 255, 0), -1)
            cv2.putText(vis, str(i), (pt[0]+15, pt[1]-15),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.35, (0, 255, 0), 1)

        info = [
            f"Frame: {'OK' if result.frame_found else 'MISS'}",
            f"Circles: {result.circles_found}",
        ]
        for i, line in enumerate(info):
            cv2.putText(vis, line, (10, 25 + i * 24),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 0), 2)
        return vis
