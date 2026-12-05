import time
import unittest

from game.camera_thread import CameraReader


class FakeCamera:
    """Returns numbered frames. Stops returning frames after `frames` reads, if set."""
    def __init__(self, delay=0.002, frames=None):
        self.delay = delay
        self.frames = frames
        self.count = 0
        self.released = False

    def read(self):
        if self.frames is not None and self.count >= self.frames:
            return False, None, 0.0
        time.sleep(self.delay)
        self.count += 1
        return True, self.count, time.monotonic()

    def release(self):
        self.released = True


def wait_until(predicate, timeout=2.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(0.005)
    return False


class TestCameraReader(unittest.TestCase):
    def test_new_frame_is_returned_once(self):
        cam = FakeCamera()
        reader = CameraReader(cam)
        try:
            self.assertTrue(wait_until(lambda: cam.count >= 3))
            ok, frame, _ = reader.read()
            self.assertTrue(ok)
            self.assertIsNotNone(frame)
            # Stop the camera thread first, so no new frame can arrive between the two reads.
            reader._stop.set()
            reader._thread.join(timeout=2.0)
            ok_a, frame_a, _ = reader.read()
            ok_b, _, _ = reader.read()
            self.assertFalse(ok_b)                    # same frame is not returned twice
            self.assertFalse(reader.failed)
        finally:
            reader.release()

    def test_latest_frame_is_the_newest(self):
        cam = FakeCamera()
        reader = CameraReader(cam)
        try:
            self.assertTrue(wait_until(lambda: cam.count >= 5))
            ok, frame, _ = reader.read()
            self.assertTrue(ok)
            self.assertGreaterEqual(frame, 5)         # got a recent frame, not frame 1
        finally:
            reader.release()

    def test_failed_camera_is_reported(self):
        cam = FakeCamera(frames=3)
        reader = CameraReader(cam)
        self.assertTrue(wait_until(lambda: reader.failed))
        reader.release()
        self.assertTrue(cam.released)

    def test_release_stops_thread_and_camera(self):
        cam = FakeCamera()
        reader = CameraReader(cam)
        reader.release()
        self.assertFalse(reader._thread.is_alive())
        self.assertTrue(cam.released)


if __name__ == "__main__":
    unittest.main()
