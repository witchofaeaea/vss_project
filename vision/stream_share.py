"""Shares the camera between the game and the always-on stream program (tools/camera_stream.py).

Only one program can open the Pi camera. So:
  * the game writes its PID to GAME_LOCK before opening the camera,
  * the stream program sees the lock, closes the camera and shows the game's frames instead
    (the game writes a small JPEG to GAME_FRAME a few times per second, with laser/targets marked),
  * when the game ends (or dies) the stream program takes the camera back.
Files live in /dev/shm (RAM), nothing is written to the SD card.
"""
import os
import time
from pathlib import Path

SHM = Path("/dev/shm") if Path("/dev/shm").is_dir() else Path("/tmp")
GAME_LOCK = SHM / "vss_game.lock"
GAME_FRAME = SHM / "vss_game_frame.jpg"


def pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def game_running() -> bool:
    try:
        pid = int(GAME_LOCK.read_text().strip())
    except (OSError, ValueError):
        return False
    return pid_alive(pid)


def acquire_game_lock() -> None:
    GAME_LOCK.write_text(str(os.getpid()))


def release_game_lock() -> None:
    try:
        if GAME_LOCK.read_text().strip() == str(os.getpid()):
            GAME_LOCK.unlink()
    except OSError:
        pass


def publish_jpeg(data: bytes) -> None:
    """Atomic write: the stream never reads half a file."""
    tmp = GAME_FRAME.with_suffix(".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, GAME_FRAME)


_last_marked = [0.0]   # time of the last frame with laser/target markers (round loop)


class FramePublisher:
    """Game side: encodes at most `fps` frames per second, smaller size, with markers.
    raw=True (camera thread, all the time the game owns the camera: name screen, calibration...)
    is skipped while the round loop sends marked frames."""

    def __init__(self, fps: float = 8.0, width: int = 960):
        self.period = 1.0 / fps
        self.width = width
        self._last = 0.0

    def maybe_publish(self, frame, laser=None, objects=(), text: str = "", boost: float = 1.0,
                      raw: bool = False) -> None:
        """boost > 1 brightens the picture (red filter: the camera image is almost black)."""
        now = time.monotonic()
        if now - self._last < self.period or frame is None:
            return
        if raw and now - _last_marked[0] < 1.0:
            return
        self._last = now
        if not raw:
            _last_marked[0] = now
        try:
            import cv2
            h, w = frame.shape[:2]
            s = self.width / float(w)
            img = cv2.resize(frame, (self.width, int(round(h * s))), interpolation=cv2.INTER_AREA)
            if boost != 1.0:
                img = cv2.convertScaleAbs(img, alpha=boost)
            for ob in objects or ():
                cx, cy = ob.center
                cv2.circle(img, (int(cx * s), int(cy * s)), max(3, int(ob.radius * s)), (255, 120, 0), 2)
            if laser is not None:
                p = (int(laser[0] * s), int(laser[1] * s))
                cv2.circle(img, p, 14, (0, 255, 255), 2)
                cv2.line(img, (p[0] - 22, p[1]), (p[0] + 22, p[1]), (0, 255, 255), 1)
                cv2.line(img, (p[0], p[1] - 22), (p[0], p[1] + 22), (0, 255, 255), 1)
            if text:
                cv2.putText(img, text, (10, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 0), 4)
                cv2.putText(img, text, (10, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 1)
            ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 75])
            if ok:
                publish_jpeg(buf.tobytes())
        except Exception:
            pass   # the stream is only for watching: never disturb the game


GAME_STATUS = SHM / "vss_game_status.json"


def publish_status(status: dict) -> None:
    """Game side: what the stream page shows next to the picture (laser seen, targets, score, shots)."""
    try:
        import json
        tmp = GAME_STATUS.with_suffix(".tmp")
        status = dict(status, t=time.time())
        tmp.write_text(json.dumps(status))
        os.replace(tmp, GAME_STATUS)
    except Exception:
        pass
