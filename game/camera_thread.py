"""Reads the camera in its own thread, so the game loop never waits for a frame.

The reader keeps only the newest frame. read() returns each frame once:
    ok=True  -> a new frame that has not been returned before
    ok=False -> no new frame yet (not an error)
If the camera stops delivering frames, `failed` becomes True.
"""
import threading
import time


class CameraReader:
    def __init__(self, camera, stream_boost: float = 1.0):
        self._camera = camera
        # the always-on camera stream (tools/camera_stream.py) shows this camera while the game owns
        # it, also on the name screen and during calibration
        self._stream_boost = stream_boost
        try:
            from vision.stream_share import FramePublisher
            self._stream = FramePublisher(fps=6.0)
        except Exception:
            self._stream = None
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._frame = None
        self._time = 0.0
        self._seq = 0
        self._returned_seq = 0
        self._failed = False
        self._thread = threading.Thread(target=self._run, name="camera-reader", daemon=True)
        self._thread.start()

    def _run(self):
        while not self._stop.is_set():
            try:
                ok, frame, frame_time = self._camera.read()
            except Exception:
                ok, frame, frame_time = False, None, 0.0
            if not ok or frame is None:
                if not self._stop.is_set():
                    self._failed = True
                break
            with self._lock:
                self._frame = frame
                self._time = frame_time
                self._seq += 1
            if self._stream is not None:
                self._stream.maybe_publish(frame, text="oyun acik", boost=self._stream_boost, raw=True)

    def read(self):
        """Same shape as Camera.read(): (ok, frame, time). ok is True only for a new frame."""
        with self._lock:
            if self._seq == self._returned_seq:
                return False, None, time.monotonic()
            self._returned_seq = self._seq
            return True, self._frame, self._time

    def lock_exposure(self, scale: float = 1.0) -> bool:
        lock = getattr(self._camera, "lock_exposure", None)
        return bool(lock(scale)) if lock is not None else False

    def set_manual(self, exposure_us: float, gain: float = 1.0, red_gain=None, blue_gain=1.0) -> bool:
        setter = getattr(self._camera, "set_manual", None)
        return bool(setter(exposure_us, gain, red_gain, blue_gain)) if setter is not None else False

    @property
    def failed(self) -> bool:
        return self._failed

    def release(self) -> None:
        self._stop.set()
        self._thread.join(timeout=2.0)
        self._camera.release()
