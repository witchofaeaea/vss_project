"""Camera set-up for the red filter (CAMERA_FILTER = "red").

Behind a red filter the picture is almost black, so auto exposure is useless: it would raise
exposure and gain to the maximum (noise, a huge laser bloom). Instead the exposure is measured
once, with a known red picture, and then stays fixed:

  1. The projector shows full-screen red (FILTER_REFERENCE_RED, ~47 % red).
  2. The camera's red level of the projected area is measured (92nd percentile of the median of a
     few frames, so the dark room around the screen does not count).
  3. Exposure is scaled until that level is about TARGET_LEVEL (a mid grey). The laser is far
     brighter than any projected red, so it saturates; the (R = 0) game picture stays near black.

Result: laser = 255, everything else = 0-15, which is what vision/filter_detector.py needs.
Takes about 2-4 s, runs at the first round and when K is pressed.
"""
from typing import Optional

import numpy as np
import pygame

from game.settings import (
    FILTER_EXPOSURE_US,
    FILTER_GAIN,
    FILTER_RED_GAIN,
    FILTER_REFERENCE_RED,
)
from game.screen_calibration import _frames

TARGET_LEVEL = 130.0       # camera level (0-255) of the reference red
LEVEL_TOLERANCE = (105.0, 160.0)
MIN_EXPOSURE_US = 150
MAX_GAIN = 8.0
MIN_USEFUL_LEVEL = 25.0    # below this at maximum exposure + gain the camera sees (almost) no red


def red_level(frames) -> float:
    """Red level of the projected area from camera frames (BGR, any int dtype)."""
    img = np.median(np.stack(frames), axis=0) if len(frames) > 1 else frames[0]
    return float(np.percentile(img[..., 2], 92))


def next_settings(exposure_us: float, gain: float, level: float, max_exposure_us: float):
    """One tuning step: returns (exposure_us, gain). Pure function (tested without a camera)."""
    if level >= 250:                       # saturated: the real level is unknown, back off a lot
        factor = 0.35
    else:
        factor = min(4.0, max(0.25, TARGET_LEVEL / max(level, 3.0)))
    total = exposure_us * gain * factor    # exposure x gain is what the sensor integrates
    if total <= max_exposure_us:           # gain 1 is enough: the cleanest picture
        return float(max(MIN_EXPOSURE_US, total)), 1.0
    return float(max_exposure_us), float(min(MAX_GAIN, total / max_exposure_us))


def tune_exposure(screen, clock, camera, max_exposure_us: float = 15000.0,
                  max_steps: int = 5) -> Optional[dict]:
    """Sets a fixed camera exposure for the red filter. Returns {"exposure_us", "gain", "level"},
    or None if the camera cannot do manual exposure / sees no red at all (reason printed)."""
    exposure, gain = float(FILTER_EXPOSURE_US), float(FILTER_GAIN)

    def draw(s):
        s.fill(FILTER_REFERENCE_RED)

    level = 0.0
    for step in range(max_steps):
        if not camera.set_manual(exposure, gain, FILTER_RED_GAIN):
            print("Filter set-up: this camera has no manual exposure; using it as it is.")
            return None
        frames = _frames(screen, clock, camera, draw, 0.75, 0.45, min_frames=2, timeout=2.5)
        if not frames:
            print("Filter set-up: no camera frames.")
            return None
        level = red_level(frames)
        print(f"Filter set-up {step + 1}: exposure {exposure:.0f} us, gain {gain:.1f}, red level {level:.0f}")
        if LEVEL_TOLERANCE[0] <= level <= LEVEL_TOLERANCE[1]:
            break
        if level < MIN_USEFUL_LEVEL and exposure >= max_exposure_us * 0.99 and gain >= MAX_GAIN * 0.99:
            print("Filter set-up FAILED: the camera sees almost no red even at maximum exposure and gain.\n"
                  "  - Is the filter a RED one (it must let red light through)?\n"
                  "  - Is the projector showing the full-screen red (is it on, is the lens cap off)?\n"
                  "  - Is the camera pointed at the projected screen?")
            return None
        exposure, gain = next_settings(exposure, gain, level, max_exposure_us)
    else:
        print(f"Filter set-up: level {level:.0f} is not exactly at the target but is used anyway.")

    print(f"Filter set-up done: exposure {exposure:.0f} us, gain {gain:.1f} (red level {level:.0f}).")
    return {"exposure_us": exposure, "gain": gain, "level": level}
