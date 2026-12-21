"""Runs the real game loop for a few seconds (dummy display, fake camera) and shoots with SPACE.
Shots with and without a visible laser must never close the game (bug of Dec 20 2026)."""
import os
import time
import unittest

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

import numpy as np
import pygame

from tests import projection_sim as ps


class FakeCamera:
    """Camera that sees the projected game picture (green screen + blue target), laser on/off."""
    def __init__(self):
        self.laser = False
        self.failed = False
        w, h = ps.SCREEN_SIZE
        import cv2
        PALETTE_BACKGROUND, PALETTE_OBJECT = (0, 140, 40), (0, 40, 220)    # the colour-detector palette
        img = np.zeros((h, w, 3), np.uint8)
        img[:] = PALETTE_BACKGROUND
        cv2.circle(img, (500, 400), 45, PALETTE_OBJECT, -1)
        self.off = [ps.camera_view(img, seed=i, exposure=0.6) for i in range(3)]
        cam = ps.screen_to_camera((900, 600))
        self.on = [ps.camera_view(img, laser_cam=cam, laser_power=0.6, seed=i, exposure=0.6) for i in range(3)]
        self.n = 0

    def read(self):
        self.n += 1
        frames = self.on if self.laser else self.off
        return True, frames[self.n % 3], time.monotonic()

    def lock_exposure(self, scale=1.0):
        return True

    def release(self):
        pass


class FakeFilterCamera:
    """Camera behind a red filter: black picture, red laser spot on/off."""
    def __init__(self, laser_screen=(900, 600)):
        from tests.test_filter_detector import filter_view
        self.laser = False
        self.failed = False
        self.manual = None
        cam = ps.screen_to_camera(laser_screen)
        self.off = [filter_view(seed=i) for i in range(3)]
        self.on = [filter_view(laser=cam, seed=i) for i in range(3)]
        self.n = 0

    def read(self):
        self.n += 1
        time.sleep(0.004)
        frames = self.on if self.laser else self.off
        return True, frames[self.n % 3], time.monotonic()

    def set_manual(self, exposure_us, gain=1.0, red_gain=None, blue_gain=1.0):
        self.manual = (exposure_us, gain, red_gain)
        return True

    def lock_exposure(self, scale=1.0):
        raise AssertionError("auto-exposure lock must not be used with the red filter")

    def release(self):
        pass


class TrackingFilterCamera(FakeFilterCamera):
    """Red-filter camera whose laser stays on the first target of the running game."""
    def __init__(self, get_sim):
        super().__init__()
        self.get_sim = get_sim

    def read(self):
        from tests.test_filter_detector import filter_view
        self.n += 1
        time.sleep(0.01)
        sim = self.get_sim()
        laser = None
        if sim is not None and self.laser:
            targets = sim.target_manager.get_targets()
            if targets:
                laser = ps.screen_to_camera(targets[0].get_position())
        return True, filter_view(laser=laser, seed=self.n % 5), time.monotonic()


class TestGameSmoke(unittest.TestCase):
    def test_shots_do_not_close_the_game(self):
        self._run(FakeCamera(), filter_on=False)

    def test_red_filter_mode_runs_and_sees_the_laser(self):
        camera = FakeFilterCamera()
        seen = self._run(camera, filter_on=True)
        self.assertGreater(seen, 5)                    # the laser was found while it was on

    def test_red_filter_laser_on_target_scores(self):
        import game.main as gm
        sims = []
        real_init = gm.GameSimulation.__init__

        def capture(self_, *a, **k):
            real_init(self_, *a, **k)
            sims.append(self_)

        gm.GameSimulation.__init__ = capture
        try:
            camera = TrackingFilterCamera(lambda: sims[0] if sims else None)
            self._run(camera, filter_on=True, laser_always_on=True)
        finally:
            gm.GameSimulation.__init__ = real_init
        self.assertGreaterEqual(sims[0].best_combo, 1)      # at least one real hit through the camera chain

    def _run(self, camera, filter_on, laser_always_on=False):
        import game.main as gm
        import game.simulation as sim
        from vision.calibration import HomographyCalibrator

        sim.SESSION_DIR = gm.SESSION_DIR = __import__("pathlib").Path("/tmp/vss_smoke_sessions")
        pygame.init()
        screen = pygame.display.set_mode(ps.SCREEN_SIZE)
        clock = pygame.time.Clock()
        font = pygame.font.SysFont(None, 28)
        ui = gm.GameUI(screen_size=ps.SCREEN_SIZE)
        calibrator = HomographyCalibrator(ps.SCREEN_SIZE)
        calibrator.calibrate([ps.screen_to_camera(p) for p in ((0, 0), (1535, 0), (1535, 863), (0, 863), (768, 432))],
                             [(0, 0), (1535, 0), (1535, 863), (0, 863), (768, 432)])

        real_get = pygame.event.get
        frame = {"n": 0}

        def events():
            frame["n"] += 1
            n = frame["n"]
            out = list(real_get())
            camera.laser = True if laser_always_on else (n // 40) % 2 == 1   # laser visible every other 40 frames
            if n % 15 == 0:
                out.append(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_SPACE))
            if n >= 240:
                out.append(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE))
            return out

        # the fake camera always shows the target at one place: switch off the "calibration looks
        # wrong" check, it would only run the dot calibration instead of the game
        old_check = gm.HomographyLearner.check
        gm.HomographyLearner.check = lambda *a, **k: None
        old_trigger, old_filter = gm.TRIGGER_SOURCE, gm.CAMERA_FILTER
        gm.TRIGGER_SOURCE = "manual"
        gm.CAMERA_FILTER = "red" if filter_on else "none"
        seen = {"n": 0}
        real_process = gm.RedFilterDetector.process

        def counting_process(self, frame, t=None):
            result = real_process(self, frame, t)
            seen["n"] += int(result.laser is not None)
            return result

        gm.RedFilterDetector.process = counting_process
        pygame.event.get = events
        try:
            action, _ = gm.run_round(screen, clock, font, ui, calibrator, camera, "smoke", {},
                                     {"locked": False, "filter_tuned": True})
        finally:
            pygame.event.get = real_get
            gm.TRIGGER_SOURCE = old_trigger
            gm.CAMERA_FILTER = old_filter
            gm.RedFilterDetector.process = real_process
            gm.HomographyLearner.check = old_check
            pygame.quit()
        self.assertEqual(action, "quit")
        self.assertGreaterEqual(frame["n"], 240)      # reached the end, did not crash on a shot
        return seen["n"]


if __name__ == "__main__":
    unittest.main()
