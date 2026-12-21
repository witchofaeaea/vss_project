"""Fake projector -> camera pipeline for tests (no hardware needed).

Models what makes the real camera image differ from the projected picture:
perspective (camera not square to the wall), colour crosstalk (projected cyan shows some red in the
camera), gamma, vignetting (projector hotspot), ambient light, blur and sensor noise.
A red laser spot (red halo + optional saturated white core) can be added at a camera position.
"""
import cv2
import numpy as np

CAMERA_SIZE = (1280, 720)
SCREEN_SIZE = (1536, 864)

# Where the projected screen lands in the camera image (TL, TR, BR, BL).
QUAD = np.float32([[150, 90], [1150, 70], [1180, 650], [120, 630]])

# Linear RGB mixing projector -> camera (rows: camera R, G, B). Off-diagonal = crosstalk.
MIX = np.float32([
    [0.80, 0.18, 0.10],
    [0.10, 0.85, 0.12],
    [0.04, 0.20, 0.90],
])


def homography():
    w, h = SCREEN_SIZE
    src = np.float32([[0, 0], [w - 1, 0], [w - 1, h - 1], [0, h - 1]])
    return cv2.getPerspectiveTransform(src, QUAD)


def screen_to_camera(pt):
    p = cv2.perspectiveTransform(np.float32([[pt]]), homography())[0, 0]
    return float(p[0]), float(p[1])


def camera_view(screen_rgb, laser_cam=None, laser_power=1.0, noise=3.0, ambient=12, seed=0, core=True,
                exposure=1.0, laser_sigma=5.0):
    """screen_rgb: HxWx3 RGB uint8 of what the game draws. Returns a BGR camera frame.
    exposure: camera exposure factor (light reaching the sensor, projector and laser alike)."""
    rng = np.random.default_rng(seed)
    cw, ch = CAMERA_SIZE
    lin = (screen_rgb.astype(np.float32) / 255.0) ** 2.2
    lin = lin @ MIX.T
    warped = cv2.warpPerspective(lin, homography(), (cw, ch), flags=cv2.INTER_LINEAR)
    mask = cv2.warpPerspective(np.ones(screen_rgb.shape[:2], np.float32), homography(), (cw, ch))

    yy, xx = np.mgrid[0:ch, 0:cw].astype(np.float32)
    vign = 1.0 - 0.35 * (((xx - cw / 2) / cw) ** 2 + ((yy - ch / 2) / ch) ** 2) * 2.5
    img = warped * vign[..., None] * 0.95

    # Room outside the projection: grey wall with a red poster (must never be taken as laser).
    room = np.full((ch, cw, 3), 0.03, np.float32)
    room[20:60, 20:200] = (0.35, 0.02, 0.02)
    img = img * mask[..., None] + room * (1 - mask[..., None])

    if laser_cam is not None:
        lx, ly = laser_cam
        d2 = (xx - lx) ** 2 + (yy - ly) ** 2
        halo = np.exp(-d2 / (2 * laser_sigma ** 2)) * 1.6 * laser_power
        img[..., 0] += halo
        img[..., 1] += halo * 0.06
        img[..., 2] += halo * 0.04
        if core:
            c = np.exp(-d2 / (2 * min(1.8, laser_sigma * 0.5) ** 2)) * 1.5 * laser_power
            img += c[..., None]

    img = cv2.GaussianBlur(img, (0, 0), 0.8) * exposure
    out = np.clip(img, 0, None) ** (1 / 2.2) * 255 + ambient
    out += rng.normal(0, noise, out.shape)
    out = np.clip(out, 0, 255).astype(np.uint8)
    return cv2.cvtColor(out, cv2.COLOR_RGB2BGR)


def flat(color):
    w, h = SCREEN_SIZE
    img = np.zeros((h, w, 3), np.uint8)
    img[:] = color
    return img
