"""
相机采集模块

支持三种相机来源:
  - CvCamera:   OpenCV VideoCapture (USB/笔记本摄像头)
  - HikCamera:  海康 MVS SDK
  - MindCamera: 迈德威视 SDK (通过 ctypes 调用 C API)

配置方式: 命令行 --camera hik|mind|cv:0
"""

import cv2
import numpy as np
from abc import ABC, abstractmethod
from typing import Optional


# ============================================================
# 抽象基类
# ============================================================

class CameraBase(ABC):
    @abstractmethod
    def open(self) -> bool: ...
    @abstractmethod
    def read(self) -> Optional[np.ndarray]: ...
    @abstractmethod
    def close(self): ...
    @property
    @abstractmethod
    def is_opened(self) -> bool: ...


# ============================================================
# OpenCV 相机
# ============================================================

class CvCamera(CameraBase):
    def __init__(self, index: int = 0, width: int = 1280, height: int = 720):
        self.index = index; self.width = width; self.height = height
        self.cap = None

    def open(self) -> bool:
        self.cap = cv2.VideoCapture(self.index)
        if not self.cap.isOpened(): return False
        self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.width)
        self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.height)
        return True

    def read(self) -> Optional[np.ndarray]:
        if self.cap is None: return None
        ok, frame = self.cap.read()
        return frame if ok else None

    def close(self):
        if self.cap: self.cap.release()

    @property
    def is_opened(self) -> bool:
        return self.cap is not None and self.cap.isOpened()


# ============================================================
# 海康 MVS 相机
# ============================================================

class HikCamera(CameraBase):
    """海康机器人 MVS SDK 相机

    需要: /opt/MVS 已安装, lib 在 LD_LIBRARY_PATH 中
    """

    def __init__(self, device_index: int = 0):
        self.device_index = device_index
        self.cam = None
        self._opened = False

    def open(self) -> bool:
        import sys, os
        # 添加 SDK Python 接口路径
        sdk_py = "/opt/MVS/Samples/64/Python/MvImport"
        if sdk_py not in sys.path:
            sys.path.append(sdk_py)

        # 确保 .so 可被 ctypes 找到
        lib_dir = "/opt/MVS/lib/64"
        if lib_dir not in os.environ.get("LD_LIBRARY_PATH", ""):
            os.environ["LD_LIBRARY_PATH"] = (
                lib_dir + ":" + os.environ.get("LD_LIBRARY_PATH", "")
            )

        from MvCameraControl_class import (
            MvCamera, MV_CC_DEVICE_INFO_LIST, MV_CC_DEVICE_INFO,
            MV_GIGE_DEVICE, MV_USB_DEVICE, MV_ACCESS_Exclusive,
            MV_TRIGGER_MODE_OFF, MV_FRAME_OUT,
            MV_CC_PIXEL_CONVERT_PARAM_EX,
        )
        from ctypes import byref, cast, POINTER, memset, sizeof

        MvCamera.MV_CC_Initialize()

        # 枚举设备
        deviceList = MV_CC_DEVICE_INFO_LIST()
        tlayerType = MV_GIGE_DEVICE | MV_USB_DEVICE
        ret = MvCamera.MV_CC_EnumDevices(tlayerType, deviceList)
        if ret != 0 or deviceList.nDeviceNum == 0:
            return False

        if self.device_index >= deviceList.nDeviceNum:
            return False

        stDevice = cast(
            deviceList.pDeviceInfo[self.device_index],
            POINTER(MV_CC_DEVICE_INFO)
        ).contents

        self.cam = MvCamera()
        ret = self.cam.MV_CC_CreateHandle(stDevice)
        if ret != 0: return False

        ret = self.cam.MV_CC_OpenDevice(MV_ACCESS_Exclusive, 0)
        if ret != 0: return False

        # 最优包大小 (GigE)
        if stDevice.nTLayerType == MV_GIGE_DEVICE:
            pkt = self.cam.MV_CC_GetOptimalPacketSize()
            if pkt > 0:
                self.cam.MV_CC_SetIntValue("GevSCPSPacketSize", pkt)

        # 关触发
        self.cam.MV_CC_SetEnumValue("TriggerMode", MV_TRIGGER_MODE_OFF)
        # 开始取流
        ret = self.cam.MV_CC_StartGrabbing()
        if ret != 0: return False

        self._opened = True
        self._store_refs()  # 保存 SDK 引用供 read 使用
        return True

    def _store_refs(self):
        """保存 read() 需要的 SDK 类和常量引用"""
        from MvCameraControl_class import (
            MV_FRAME_OUT, MV_CC_PIXEL_CONVERT_PARAM_EX,
            PixelType_Gvsp_Mono8, PixelType_Gvsp_RGB8_Packed,
        )
        from ctypes import byref, memset, sizeof, c_ubyte
        import numpy as _np
        self._MV_FRAME_OUT = MV_FRAME_OUT
        self._MV_CC_PIXEL_CONVERT_PARAM_EX = MV_CC_PIXEL_CONVERT_PARAM_EX
        self._PixelType_Gvsp_Mono8 = PixelType_Gvsp_Mono8
        self._PixelType_Gvsp_RGB8_Packed = PixelType_Gvsp_RGB8_Packed
        self._byref = byref
        self._memset = memset
        self._sizeof = sizeof
        self._c_ubyte = c_ubyte
        self._np = _np

    def read(self) -> Optional[np.ndarray]:
        if not self._opened or self.cam is None:
            return None

        stFrame = self._MV_FRAME_OUT()
        self._memset(self._byref(stFrame), 0, self._sizeof(stFrame))

        ret = self.cam.MV_CC_GetImageBuffer(stFrame, 1000)
        if ret != 0 or stFrame.pBufAddr is None:
            return None

        w, h = stFrame.stFrameInfo.nWidth, stFrame.stFrameInfo.nHeight

        # 判断像素格式 → 转换
        pixel_type = stFrame.stFrameInfo.enPixelType
        if pixel_type in self._MONO_TYPES():
            nChannel, dstType, elemSize = 1, self._PixelType_Gvsp_Mono8, 1
        else:
            nChannel, dstType, elemSize = 3, self._PixelType_Gvsp_RGB8_Packed, 3

        bufLen = nChannel * w * h
        DstBuffer = (self._c_ubyte * bufLen)()

        stConv = self._MV_CC_PIXEL_CONVERT_PARAM_EX()
        self._memset(self._byref(stConv), 0, self._sizeof(stConv))
        stConv.nWidth = w
        stConv.nHeight = h
        stConv.enSrcPixelType = pixel_type
        stConv.pSrcData = stFrame.pBufAddr
        stConv.nSrcDataLen = stFrame.stFrameInfo.nFrameLen
        stConv.enDstPixelType = dstType
        stConv.pDstBuffer = DstBuffer
        stConv.nDstBufferSize = bufLen

        ret = self.cam.MV_CC_ConvertPixelTypeEx(stConv)
        self.cam.MV_CC_FreeImageBuffer(stFrame)
        if ret != 0:
            return None

        if nChannel == 1:
            arr = self._np.frombuffer(DstBuffer, dtype=self._np.ubyte, count=bufLen)
            img = arr.reshape(h, w)
            img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
        else:
            arr = self._np.frombuffer(DstBuffer, dtype=self._np.ubyte, count=bufLen)
            img = arr.reshape(h, w, 3).copy()
        return img

    @staticmethod
    def _MONO_TYPES():
        from MvCameraControl_class import (
            PixelType_Gvsp_Mono8, PixelType_Gvsp_Mono10,
            PixelType_Gvsp_Mono10_Packed, PixelType_Gvsp_Mono12,
            PixelType_Gvsp_Mono12_Packed,
        )
        return {PixelType_Gvsp_Mono8, PixelType_Gvsp_Mono10,
                PixelType_Gvsp_Mono10_Packed, PixelType_Gvsp_Mono12,
                PixelType_Gvsp_Mono12_Packed}

    def close(self):
        if self.cam and self._opened:
            self.cam.MV_CC_StopGrabbing()
            self.cam.MV_CC_CloseDevice()
            self.cam.MV_CC_DestroyHandle()
            from MvCameraControl_class import MvCamera
            MvCamera.MV_CC_Finalize()
            self._opened = False

    @property
    def is_opened(self) -> bool:
        return self._opened


# ============================================================
# 迈德威视相机
# ============================================================

class MindCamera(CameraBase):
    """迈德威视 SDK 相机 (通过 ctypes 调用 libCamera.so)"""

    def __init__(self, device_index: int = 0):
        self.device_index = device_index
        self.hdev = None
        self._rgb_buf = None
        self._raw_buf = None
        self._w = self._h = 0
        self._lib = None
        self._opened = False

    def open(self) -> bool:
        import ctypes, os

        # 加载 SDK（迈德威视官方库名是 libMVSDK.so）
        lib_paths = [
            "/usr/lib/libMVSDK.so",
            "/usr/local/lib/libMVSDK.so",
            "/lib/libMVSDK.so",
            os.path.expanduser("~/mindvision/lib/libMVSDK.so"),
        ]
        for p in lib_paths:
            if os.path.exists(p):
                self._lib = ctypes.CDLL(p)
                break
        if self._lib is None:
            # 兜底：交给动态链接器按库名查找（ldconfig 已注册 libMVSDK.so）
            try:
                self._lib = ctypes.CDLL("libMVSDK.so")
            except OSError:
                pass

        if self._lib is None:
            print("[MindCamera] 找不到 libMVSDK.so, 请安装 MindVision SDK")
            return False

        # 枚举
        self._lib.CameraEnumerateDevice.restype = ctypes.c_int
        self._lib.CameraInit.restype = ctypes.c_int
        self._lib.CameraPlay.restype = ctypes.c_int
        self._lib.CameraGetImageBuffer.restype = ctypes.c_int
        self._lib.CameraImageProcess.restype = ctypes.c_int
        self._lib.CameraReleaseImageBuffer.restype = ctypes.c_int
        self._lib.CameraStop.restype = ctypes.c_int
        self._lib.CameraUnInit.restype = ctypes.c_int

        devs = (ctypes.c_char * 128 * 4)()
        cnt = ctypes.c_int(4)
        self._lib.CameraEnumerateDevice(devs, ctypes.byref(cnt))
        if cnt.value == 0:
            return False

        hdev = ctypes.c_int(-1)
        ret = self._lib.CameraInit(ctypes.byref(devs[0]), -1, -1,
                                   ctypes.byref(hdev))
        if ret != 0:
            return False
        self.hdev = hdev.value

        # 设置 BGR8 输出
        self._lib.CameraSetIspOutFormat(
            ctypes.c_int(self.hdev),
            ctypes.c_int(0),  # CAMERA_MEDIA_TYPE_BGR8 = 0
        )
        self._lib.CameraSetAeState(ctypes.c_int(self.hdev), ctypes.c_int(0))
        self._lib.CameraSetExposureTime(ctypes.c_int(self.hdev),
                                        ctypes.c_double(3000))

        # 获取分辨率（简单方式：先 Play 再读一帧获取尺寸）
        self._lib.CameraPlay(ctypes.c_int(self.hdev))

        self._opened = True
        return True

    def read(self) -> Optional[np.ndarray]:
        if not self._opened or self.hdev is None:
            return None

        import ctypes

        hdr = (ctypes.c_char * 1024)()  # tSdkFrameHead placeholder
        pRaw = ctypes.POINTER(ctypes.c_ubyte)()
        ret = self._lib.CameraGetImageBuffer(
            ctypes.c_int(self.hdev),
            ctypes.byref(hdr),
            ctypes.byref(pRaw),
            ctypes.c_uint(1000),
        )
        if ret != 0 or not pRaw:
            return None

        # 从 hdr 中读宽高 (偏移量取决于 SDK 版本, 这里用常见布局)
        # tSdkFrameHead 前几个字段: uchar[64] 保留, iWidth(int), iHeight(int)
        import struct
        w = struct.unpack_from('i', hdr, 64)[0]
        h = struct.unpack_from('i', hdr, 68)[0]

        if w <= 0 or h <= 0:
            # 默认用常见分辨率
            w, h = 1280, 1024

        if self._w != w or self._h != h:
            self._w, self._h = w, h
            # 分配 buffer
            self._rgb_buf = (ctypes.c_ubyte * (w * h * 3))()

        self._lib.CameraImageProcess(
            ctypes.c_int(self.hdev), pRaw, self._rgb_buf,
            ctypes.byref(hdr),
        )
        self._lib.CameraReleaseImageBuffer(
            ctypes.c_int(self.hdev), pRaw,
        )

        arr = np.ctypeslib.as_array(self._rgb_buf)
        img = arr.reshape(h, w, 3).copy()
        return img

    def close(self):
        if self.hdev is not None and self._opened:
            self._lib.CameraStop(ctypes.c_int(self.hdev))
            self._lib.CameraUnInit(ctypes.c_int(self.hdev))
            self._opened = False

    @property
    def is_opened(self) -> bool:
        return self._opened


# ============================================================
# 工具函数
# ============================================================

def undistort_image(img: np.ndarray, K: np.ndarray, D: np.ndarray) -> np.ndarray:
    h, w = img.shape[:2]
    map1, map2 = cv2.initUndistortRectifyMap(K, D, None, K, (w, h), cv2.CV_16SC2)
    return cv2.remap(img, map1, map2, cv2.INTER_LINEAR)


def create_camera(name: str) -> CameraBase:
    """工厂函数: 'cv:0' → CvCamera, 'hik:0' → HikCamera, 'mind:0' → MindCamera"""
    parts = name.split(":")
    kind = parts[0].lower()
    idx = int(parts[1]) if len(parts) > 1 else 0

    if kind in ("cv", "usb"):
        return CvCamera(index=idx)
    elif kind == "hik":
        return HikCamera(device_index=idx)
    elif kind == "mind":
        return MindCamera(device_index=idx)
    else:
        raise ValueError(f"未知相机类型: {kind}, 支持: cv, hik, mind")
