"""Colour calibration before each round (about 2 s, no text on screen).

1. (first round only) Project a game-like picture so auto exposure / white balance settle,
   then lock them at EXPOSURE_SCALE of the auto value.
2. Project BACKGROUND full screen, record frames.
3. Project OBJECT full screen, record frames.
The camera now knows how both projected colours really look at every pixel
(vision.scene_detector.build_color_model).
"""
import time

import pygame

from game.settings import (
    PALETTE_BACKGROUND,
    PALETTE_OBJECT,
    EXPOSURE_SCALE,
    CALIBRATION_SETTLE_S,
    CALIBRATION_SKIP_S,
    CALIBRATION_FRAMES,
    FPS,
)
from vision.scene_detector import CalibrationError, DetectorConfig, SceneDetector, build_color_model


class Aborted(Exception):
    pass


def _pump():
    for event in pygame.event.get():
        if event.type == pygame.QUIT or (event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE):
            raise Aborted()


def _show(screen, clock, draw, seconds, camera=None, frames_needed=0, skip=0.0):
    """Shows `draw` for `seconds` (or until enough frames are collected after `skip`)."""
    frames = []
    start = time.monotonic()
    while True:
        _pump()
        draw(screen)
        pygame.display.flip()
        clock.tick(FPS)
        now = time.monotonic() - start
        if camera is not None and now >= skip:
            ok, frame, _ = camera.read()
            if ok and frame is not None:
                frames.append(frame.copy())
        if frames_needed and len(frames) >= frames_needed:
            return frames
        if now >= seconds:
            return frames


def _game_like(screen):
    screen.fill(PALETTE_BACKGROUND)
    w, h = screen.get_size()
    r = max(20, h // 14)
    for fx, fy in ((0.25, 0.35), (0.7, 0.3), (0.5, 0.7), (0.15, 0.8), (0.85, 0.75)):
        pygame.draw.circle(screen, PALETTE_OBJECT, (int(w * fx), int(h * fy)), r)


def calibrate(screen, clock, camera, lock_exposure=True, config=None):
    """Returns a SceneDetector, or None if calibration failed (reason is printed).
    Raises Aborted on ESC / window close."""
    if lock_exposure:
        _show(screen, clock, _game_like, CALIBRATION_SETTLE_S)
        try:
            locked = camera.lock_exposure(EXPOSURE_SCALE)
        except Exception as error:      # a camera driver error must not close the game
            print("Camera exposure lock failed:", error)
            locked = False
        if locked:
            _show(screen, clock, _game_like, 0.4)   # new exposure takes a few frames
        else:
            print("Camera exposure could not be locked; references will follow drift instead.")

    timeout = CALIBRATION_SKIP_S + 2.0
    bg = _show(screen, clock, lambda s: s.fill(PALETTE_BACKGROUND), timeout, camera,
               CALIBRATION_FRAMES, CALIBRATION_SKIP_S)
    obj = _show(screen, clock, lambda s: s.fill(PALETTE_OBJECT), timeout, camera,
                CALIBRATION_FRAMES, CALIBRATION_SKIP_S)

    try:
        cfg = config or DetectorConfig()
        model = build_color_model(bg, obj, cfg)
    except CalibrationError as error:
        print("Colour calibration failed:", error)
        return None

    for warning in model.warnings():
        print("Colour calibration warning:", warning)
    print(f"Colour calibration OK: laser threshold {model.laser_rise}, "
          f"screen corners {'found' if model.quad is not None else 'not found'}")
    return SceneDetector(model, cfg)
