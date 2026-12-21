"""Automatic camera -> screen calibration with projected dots (no laser, nobody has to aim).

The game shows the normal background, then one cyan dot at a time at known screen positions.
For every dot the camera image is compared with the background-only image: the only thing that
changed is the dot, so its camera position is found reliably (room, people, a red poster or the
laser do not matter: the comparison uses the green channel, which the red laser barely changes).
9 dot pairs -> homography -> saved to calibration.json, so it runs ONCE, not every game.
Takes about 4 s. Press K in the game to redo it (e.g. after the camera or projector moved).
"""
import time

import cv2
import numpy as np
import pygame

from game.settings import PALETTE_BACKGROUND, PALETTE_OBJECT, FPS, FILTER_CAL_DOT
from game.color_calibration import Aborted, _pump

SETTLE_S = 0.8        # auto exposure settles on the background
SKIP_S = 0.25         # projector + camera delay after a dot appears
DOT_S = 0.55          # time per dot (including SKIP_S)
GRID = (3, 3)
MARGIN = 0.12


def dot_positions(screen_size, grid=GRID, margin=MARGIN):
    w, h = screen_size
    cols, rows = grid
    xs = np.linspace(margin * w, (1 - margin) * w, cols)
    ys = np.linspace(margin * h, (1 - margin) * h, rows)
    return [(float(x), float(y)) for y in ys for x in xs]


def _frames(screen, clock, camera, draw, seconds, skip, min_frames=0, timeout=2.0):
    """Shows `draw` for `seconds`; frames after `skip` are kept. Keeps going (up to `timeout`)
    until at least `min_frames` were kept, so a slow camera still gets its frames."""
    frames, start = [], time.monotonic()
    while True:
        elapsed = time.monotonic() - start
        if elapsed >= seconds and (len(frames) >= min_frames or elapsed >= timeout):
            break
        _pump()
        draw(screen)
        pygame.display.flip()
        clock.tick(FPS)
        ok, frame, _ = camera.read()
        if ok and frame is not None and time.monotonic() - start >= skip:
            frames.append(frame.astype(np.int16))
    return frames


def find_dot(baseline, frames, min_rise=25, channel=1, blur=2.0):
    """Camera position of the dot = where `channel` changed most compared with the background image.
    Default channel 1 = GREEN (cyan dot on green: green rises; dark-blue dot on white: green drops;
    the red laser barely changes green). Behind a red filter the dot is RED and only channel 2
    (red) shows it; a bigger `blur` then removes the (tiny) laser spot, which is also red."""
    if not frames:
        return None
    img = np.median(np.stack(frames), axis=0) if len(frames) > 1 else frames[0]
    rise = np.clip(np.abs(img[..., channel] - baseline[..., channel]), 0, 255).astype(np.float32)
    rise = cv2.GaussianBlur(rise, (0, 0), blur)
    peak = float(rise.max())
    if peak < min_rise:
        return None
    mask = (rise > 0.5 * peak).astype(np.uint8)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
    if count <= 1:
        return None
    best = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    if stats[best, cv2.CC_STAT_AREA] > 0.05 * mask.size:     # half the image changed = not a dot
        return None
    ys, xs = np.nonzero(labels == best)
    w = rise[ys, xs]
    return float((w * xs).sum() / w.sum()), float((w * ys).sum() / w.sum())


def calibrate_screen(screen, clock, camera, calibrator, save_path=None, filter_mode=False):
    """Returns the mean reprojection error in screen px, or None if it failed (reason printed).
    Raises Aborted on ESC.

    filter_mode=True (red filter on the camera): the dots are drawn RED (FILTER_CAL_DOT), the only
    colour such a camera sees, and are searched in the red channel. Red is used ONLY here; during a
    round nothing red is ever drawn."""
    size = screen.get_size()
    radius = max(12, size[1] // 28)
    dot_color = FILTER_CAL_DOT if filter_mode else PALETTE_OBJECT
    channel, blur, min_rise = (2, 5.0, 30) if filter_mode else (1, 2.0, 25)

    def background(s):
        s.fill(PALETTE_BACKGROUND)

    _frames(screen, clock, camera, background, SETTLE_S, SETTLE_S)          # just wait
    base_frames = _frames(screen, clock, camera, background, 0.45, 0.1, min_frames=3)
    if not base_frames:
        print("Screen calibration: no camera frames.")
        return None
    baseline = np.median(np.stack(base_frames), axis=0)

    cam_pts, scr_pts = [], []
    for pos in dot_positions(size):
        def draw(s, pos=pos):
            s.fill(PALETTE_BACKGROUND)
            pygame.draw.circle(s, dot_color, (int(pos[0]), int(pos[1])), radius)
        found = find_dot(baseline, _frames(screen, clock, camera, draw, DOT_S, SKIP_S, min_frames=2),
                         min_rise=min_rise, channel=channel, blur=blur)
        if found is not None:
            cam_pts.append(found)
            scr_pts.append(pos)

    if len(cam_pts) < 6:
        print(f"Screen calibration failed: only {len(cam_pts)} of {GRID[0] * GRID[1]} dots seen by the camera.")
        if filter_mode:
            print("  Red filter: the dots are red. Check that the filter lets red through, the exposure "
                  "set-up passed (see 'Filter set-up' lines above) and the camera sees the projected screen.")
        return None

    H, inliers = cv2.findHomography(np.float32(cam_pts), np.float32(scr_pts), cv2.RANSAC, 0.03 * size[0])
    if H is None or inliers.sum() < 6:
        print("Screen calibration failed: dots do not fit one screen plane (camera moved?).")
        return None
    keep = inliers.ravel() > 0
    error = calibrator.calibrate([p for p, k in zip(cam_pts, keep) if k], [p for p, k in zip(scr_pts, keep) if k])
    print(f"Screen calibration OK: {int(keep.sum())} dots, mean error {error:.1f} px")
    if save_path is not None:
        calibrator.save(str(save_path))
    return error
