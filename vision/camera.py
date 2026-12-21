"""Kamera acici: Raspberry Pi kamerasi (Picamera2) veya OpenCV VideoCapture.

Raspberry Pi OS Bookworm'da CSI kamera (ribbon kablolu Pi kamerasi) cv2.VideoCapture(0)
ile guvenilir calismaz; libcamera uzerinden Picamera2 kullanilir.
Bilgisayarda gelistirirken USB webcam / video dosyasi icin VideoCapture kullanilir.

Kullanim:
    cam = open_camera("picamera", size=(1280, 720), fps=120, exposure_us=2000)
    ok, frame, t = cam.read()   # frame BGR, t = yakalama ani (time.monotonic)
    cam.release()
"""
import sys
import time
from typing import Optional, Tuple, Union

import cv2
import numpy as np

FrameResult = Tuple[bool, Optional[np.ndarray], float]


class Camera:
    def read(self) -> FrameResult:
        raise NotImplementedError

    def lock_exposure(self, scale: float = 1.0) -> bool:
        """Freezes exposure, gain and white balance at the current auto values.
        scale < 1 makes the image darker (keeps the laser from saturating).
        Colour calibration only stays valid while these do not change. Returns True if locked."""
        return False

    def set_manual(self, exposure_us: float, gain: float = 1.0, red_gain: Optional[float] = None,
                   blue_gain: Optional[float] = 1.0) -> bool:
        """Fixed exposure (microseconds), analogue gain and white balance gains. Used with a red
        filter: auto exposure would see an almost black picture and turn everything up to the
        maximum (noise, a huge laser bloom). Returns True if the camera accepted it."""
        return False

    def release(self) -> None:
        pass


class OpenCvCamera(Camera):
    def __init__(self, source: Union[int, str], size: Optional[Tuple[int, int]] = None, fps: Optional[float] = None):
        self.cap = cv2.VideoCapture(source)
        if not self.cap.isOpened():
            raise RuntimeError(f"Kamera acilamadi: {source}")
        if size:
            self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, size[0])
            self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, size[1])
        if fps:
            self.cap.set(cv2.CAP_PROP_FPS, fps)
        # Tampon ne kadar kucukse kare o kadar taze (destekleyen backend'lerde)
        self.cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)

    def read(self) -> FrameResult:
        ok, frame = self.cap.read()
        return ok, frame, time.monotonic()

    def lock_exposure(self, scale: float = 1.0) -> bool:
        """Best effort: webcam drivers differ. The scene detector also follows slow drift."""
        try:
            exposure = self.cap.get(cv2.CAP_PROP_EXPOSURE)
            self.cap.set(cv2.CAP_PROP_AUTO_WB, 0)
            # "manual" is 0.25 on Windows (DirectShow/MSMF) and 1 on Linux (V4L2)
            self.cap.set(cv2.CAP_PROP_AUTO_EXPOSURE, 0.25 if sys.platform.startswith("win") else 1)
            if exposure:
                self.cap.set(cv2.CAP_PROP_EXPOSURE, exposure)
            return True
        except Exception:
            return False

    def release(self) -> None:
        self.cap.release()


class PiCamera(Camera):
    """Picamera2 ile CSI kamera. Sadece Raspberry Pi'de calisir.

    exposure_us: Lazer tespiti icin pozlamayi dusuk tutmak en etkili yontemdir.
    Pozlama kisa olunca projektor goruntusu ve ortam isigi kararir, lazer noktasi
    parlak ve kirmizi kalir (merkezi beyaza patlamaz). None = otomatik pozlama.
    """

    def __init__(self, size: Tuple[int, int] = (1280, 720), fps: float = 120.0,
                 exposure_us: Optional[int] = None, gain: Optional[float] = None,
                 focus: Optional[float] = 0.6):
        """focus: sabit odak mesafesi (dioptri). 0.6 ~ 1.7 m, None = otomatik odak.
        Oto odak lazer noktasi ile projektor arasinda kayar; sabit odak bunu onler."""
        from picamera2 import Picamera2  # Pi disinda import edilmez

        self.picam = Picamera2()
        controls = {"FrameRate": float(fps)}
        if exposure_us is not None:
            controls.update({"AeEnable": False, "ExposureTime": int(exposure_us)})
        if gain is not None:
            controls["AnalogueGain"] = float(gain)
        if focus is not None:
            controls.update({"AfMode": 0, "LensPosition": float(focus)})  # 0 = manuel odak
        # "RGB888" Picamera2'de bellekte BGR sirasindadir -> OpenCV ile dogrudan uyumlu
        config = self.picam.create_video_configuration(
            main={"size": tuple(size), "format": "RGB888"},
            controls=controls,
            buffer_count=2,
        )
        self.picam.configure(config)
        self.picam.start()
        self._metadata = {}

    def read(self) -> FrameResult:
        request = self.picam.capture_request()
        try:
            frame = request.make_array("main")
            self._metadata = request.get_metadata()
        finally:
            request.release()
        return frame is not None, frame, time.monotonic()

    def lock_exposure(self, scale: float = 1.0) -> bool:
        md = self._metadata
        if not md or "ExposureTime" not in md:
            return False
        controls = {
            "AeEnable": False,
            "ExposureTime": max(100, int(md["ExposureTime"] * scale)),
            "AnalogueGain": float(md.get("AnalogueGain", 1.0)),
        }
        if "ColourGains" in md:
            controls.update({"AwbEnable": False, "ColourGains": tuple(md["ColourGains"])})
        self.picam.set_controls(controls)
        print("Camera locked:", controls)
        return True

    def set_manual(self, exposure_us: float, gain: float = 1.0, red_gain: Optional[float] = None,
                   blue_gain: Optional[float] = 1.0) -> bool:
        controls = {"AeEnable": False, "ExposureTime": max(100, int(exposure_us)),
                    "AnalogueGain": max(1.0, float(gain))}
        if red_gain is not None:
            controls.update({"AwbEnable": False, "ColourGains": (float(red_gain), float(blue_gain or 1.0))})
        self.picam.set_controls(controls)
        return True

    def release(self) -> None:
        self.picam.stop()
        self.picam.close()


def open_camera(source: Union[int, str] = "picamera", size: Optional[Tuple[int, int]] = (1280, 720),
                fps: Optional[float] = 120.0, exposure_us: Optional[int] = None,
                focus: Optional[float] = 0.6, gain: Optional[float] = None) -> Camera:
    """source: "picamera" | kamera indeksi (0) | stream URL | video dosyasi yolu."""
    if source == "picamera":
        return PiCamera(size=size or (1280, 720), fps=fps or 120.0,
                        exposure_us=exposure_us, gain=gain, focus=focus)
    if isinstance(source, str) and source.isdigit():
        source = int(source)
    return OpenCvCamera(source, size=size, fps=fps)
