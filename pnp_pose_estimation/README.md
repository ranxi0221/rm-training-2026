# 实物目标板识别与相机系位姿解算

基于 ROS2 的目标板实时识别与 PnP 位姿解算。相机检测目标板的
黑色方框四角 + 中心黑圆，用 **PnP** 解算目标板相对相机坐标系的三维位置与姿态，
并实时输出与可视化。支持 **迈德威视 (mindvision)** 和 **海康 (hik)** 两种相机便捷切换。

---

## 一、目标板尺寸来源

目标板为白纸中央印刷的图案，实测尺寸如下（`configs/target_board.yaml` 与
`ros2_pkg/config/target_board.yaml`）：

| 特征 | 尺寸 | 用途 |
|------|------|------|
| 黑色方框外沿 | **15 × 15 cm**（正方形） | 4 个角点作为 PnP 的 4 个共面 3D 点 |
| 中心黑圆 | **直径 5 cm** | 圆心作为 PnP 的第 5 个点，提高解算稳定性 |

目标板坐标系：原点在方框**左上角**，X 向右、Y 向下、Z 垂直板面向外（板面 z=0）。

> 尺寸为实物用尺子测量所得。修改目标板时只需改 `target_board.yaml` 的 `frame.width/height`，
> 3D 模型 (`src/board/object_points.py`) 会自动按新尺寸生成，无需改代码。

---

## 二、编译方式

本包为 `ament_python` 包，源码在 `ros2_pkg/`。需与迈德威视相机包
`mindvision_camera`（位于仓库 `project/mindvision_camera`）放在同一 ROS2 工作空间的
`src/` 下。

```bash
cd ~/rm-training-2026          # colcon 工作空间根目录
colcon build --packages-select mindvision_camera pnp_pose_estimation
source install/setup.bash
```

依赖：`rclpy` `sensor_msgs` `geometry_msgs` `std_msgs` `cv_bridge`
`python3-opencv` `python3-numpy` `python3-yaml` `python3-scipy`。
相机 SDK：迈德威视 `libMVSDK.so`（`/usr/lib`）；海康需 `/opt/MVS`。

---

## 三、运行方式

一条 launch 命令即可启动「相机节点 + PnP 解算节点」，用 `camera:=` 切换相机：

```bash
# 迈德威视相机（默认）
ros2 launch pnp_pose_estimation pnp.launch.py camera:=mind

# 海康相机
ros2 launch pnp_pose_estimation pnp.launch.py camera:=hik
```

两种相机节点都发布同一个话题 `/image_raw`，PnP 节点订阅它，因此切换相机无需改任何代码。

---

## 四、输入图像话题

| 话题 | 类型 | 说明 |
|------|------|------|
| `/image_raw` | `sensor_msgs/Image` (bgr8) | 相机节点发布，PnP 节点订阅 |

---

## 五、输出结果查看方式

PnP 节点发布以下话题：

| 话题 | 类型 | 内容 |
|------|------|------|
| `/pnp/pose` | `geometry_msgs/PoseStamped` | 位置(m) + 姿态(四元数) |
| `/pnp/result_text` | `std_msgs/String` | 文本：`XYZ(m)` 与 `RPY(deg)` |
| `/pnp/debug_image` | `sensor_msgs/Image` | 调试图：红框(四角)+绿框(圆)+坐标轴+数值 |

查看方式（另开终端，先 `source install/setup.bash`）：

```bash
# 看三维位置 + 姿态数值
ros2 topic echo /pnp/result_text

# 看位姿话题（含四元数）
ros2 topic echo /pnp/pose

# 看调试图像（检测框 / 关键点 / 坐标轴）
ros2 run rqt_image_view rqt_image_view /pnp/debug_image
```

> **若 rqt 报 Qt "xcb" 插件错误**（Wayland 环境常见），改用本仓库自带的轻量查看脚本，
> 用 OpenCV 窗口显示，不依赖 rqt：
> ```bash
> QT_QPA_PLATFORM=xcb python3 pnp_pose_estimation/scripts/view_debug.py
> ```

调试图上：**红色**四边形+TL/TR/BR/BL 标注 = 检测到的方框四角；**绿色**椭圆/圆 = 检测到
的中心圆；**RGB 三色坐标轴**画在左上角原点 = PnP 解出的位姿；左上角文字 = 实时 XYZ/RPY。

结果合理性：目标板远离相机 → Z 增大；左右移动 → X 变化；上下移动 → Y 变化；
转动/倾斜目标板 → RPY 角度相应变化。

---

## 六、相机标定

PnP 依赖准确的相机内参。**每台相机+镜头必须单独标定**（内参不通用：本项目实测
迈德威视 fx≈2085、海康 fx≈871，差 2.4 倍）。两套标定分别存放，launch 按 `camera:=`
自动选用：

| 相机 | 标定文件 | 实测 |
|------|----------|------|
| mind | `configs/camera_mind.yaml` | 1280×1024，RMS ≈ 0.09px |
| hik  | `configs/camera_hik.yaml`  | 1280×1024，RMS ≈ 0.12px |

标定流程（棋盘格标定板，内角点 11×8、格子 15mm，按实物填）：

```bash
# 1. 启动对应相机节点后，采集棋盘格图（空格保存，覆盖不同位置/角度/远近，15~25 张）
QT_QPA_PLATFORM=xcb python3 pnp_pose_estimation/scripts/capture_calib.py --out data/calib_shots

# 2. 标定，输出到对应相机的文件（hik 换成 camera_hik.yaml）
cd pnp_pose_estimation
PYTHONPATH=src python3 -m camera.camera_calibration \
  --image-dir data/calib_shots --pattern 11 8 --square-size 15 \
  --output configs/camera_mind.yaml

# 3. 同步到 ROS2 包配置
cp configs/camera_mind.yaml ros2_pkg/config/camera_mind.yaml
```

> - 标定质量看 RMS（重投影误差）：<0.5px 好，删掉误差明显偏大的坏图可显著降低。
> - 运行时若相机输出分辨率与标定分辨率不同，PnP 节点会按比例自动缩放内参 K（见
>   `src/pnp/pnp_solver.py: scale_K`），避免距离系统性偏差。

---

## 七、目录结构

```
pnp_pose_estimation/
├── README.md                     # 本文件
├── configs/                      # 配置（离线脚本用）
│   ├── camera_mind.yaml          #   迈德威视内参+畸变（标定输出）
│   ├── camera_hik.yaml           #   海康内参+畸变（标定输出）
│   └── target_board.yaml         #   目标板物理尺寸
├── src/                          # 纯 Python 核心算法（不依赖 ROS）
│   ├── detection/
│   │   └── feature_detector.py   #   目标板检测：方框四角 + 中心圆（核心）
│   ├── board/
│   │   └── object_points.py      #   目标板 3D 模型 + 2D/3D 点匹配
│   ├── pnp/
│   │   ├── pnp_solver.py         #   PnP 解算(RANSAC+LM) + K 分辨率缩放
│   │   └── pose_filter.py        #   位姿平滑(EMA) + 短暂掉帧保持
│   └── camera/
│       ├── camera_capture.py     #   相机采集(cv/hik/mind) + 去畸变
│       └── camera_calibration.py #   棋盘格标定
├── ros2_pkg/                     # ROS2 包 (ament_python)
│   ├── pnp_pose_estimation/
│   │   ├── pnp_node.py           #   PnP 解算节点(订阅图像→发布位姿/调试图)
│   │   └── hik_camera_node.py    #   海康相机节点(发布 /image_raw)
│   ├── launch/pnp.launch.py      #   启动入口，camera:= 切换相机
│   ├── config/                   #   随包安装的配置副本
│   └── setup.py                  #   入口注册
├── scripts/                      # 独立工具脚本
│   ├── capture_calib.py          #   采集标定图
│   ├── view_debug.py             #   查看调试图(替代 rqt)
│   └── step5_realtime.py         #   离线实时演示(不经 ROS，直连相机)
├── tests/                        # 单元测试(pytest)
└── data/                         # 采集的图像
```

数据流：`相机节点 → /image_raw → pnp_node`（`feature_detector` 检测 →
`object_points` 匹配 2D/3D → `pnp_solver` 解算 → `pose_filter` 平滑）
`→ /pnp/pose + /pnp/result_text + /pnp/debug_image`。

---

## 八、测试

```bash
cd pnp_pose_estimation
PYTHONPATH=src python3 -m pytest tests/ -q
```

覆盖：3D 模型点生成、PnP 位姿还原、内参分辨率缩放、旋转转欧拉角。
