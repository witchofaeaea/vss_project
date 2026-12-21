"""Virtual Shooting Simulator: projected ring targets, laser gun, Pi camera.

Round flow:
  name -> targets move right away (no calibration screen) -> first shot starts the 60 s timer -> targets move, shrink and escape, rings give x3/x2/x1,
  hits in a row raise the combo multiplier -> game over table.

Keys: ESC quit, SPACE shot (every mode), K screen calibration (dots), V camera preview on/off, D debug view (camera classification),\nC redo colour calibration,
SPACE / mouse click = shot in laptop test mode.
"""
import atexit
import os
import shutil
import subprocess
import time
import traceback
from pathlib import Path

import cv2
import numpy as np
import pygame

from game.settings import (
    SCREEN_WIDTH,
    SCREEN_HEIGHT,
    FPS,
    FULLSCREEN,
    GAME_DURATION,
    BACKGROUND_COLOR,
    PALETTE_OBJECT,
    PALETTE_BACKGROUND,
    HUD_COLOR,
    HUD_HEIGHT,
    MISS_COLOR,
    LASER_OK_COLOR,
    SHOW_CAMERA_PREVIEW,
    HUD_TEXT_IN_ROUND,
    PREVIEW_WIDTH_FRACTION,
    EXPOSURE_SCALE,
    BACKGROUND_STYLE,
    EFFECT_TEXT_COLOR,
    TRIGGER_MIN_INTERVAL,
    CAMERA_FILTER,
    FILTER_EXPOSURE_US,
    FILTER_GAIN,
    FILTER_RED_GAIN,
    FILTER_HIT_TOLERANCE,
    LASER_CONFIRM_FRAMES,
)
from game.target_manager import TargetManager
from game.scoring import Scoring
from game.ui import GameUI
from game.simulation import GameSimulation, SceneHit, SESSION_DIR
from game.name_input import ask_player_name
from game.camera_thread import CameraReader
from game.leaderboard_view import draw_button, draw_score_matrix
from game import color_calibration, filter_setup
from game.screen_calibration import calibrate_screen

from vision.camera import open_camera
from vision import stream_share
from vision.hsv_filter import create_red_laser_mask
from vision.blob_detector import extract_laser_centroid
from vision.calibration import HomographyCalibrator
from vision.scene_detector import AutoSceneDetector, SceneDetector, debug_image
from vision.robust_detector import RobustAutoSceneDetector
from vision.white_detector import WhiteSceneDetector
from vision.filter_detector import RedFilterDetector, LaserGate
from game.auto_mapping import HomographyLearner
from backend.session_reader import archive_sessions, known_player_names, load_sessions, score_matrix


# One switch for the real setup (Pi camera + ESP32 gun + projector).
# False = laptop test: webcam, mouse clicks or SPACE shoot.
HARDWARE_MODE = True

CAMERA_SOURCE = "picamera"
CAMERA_SIZE = (1280, 720)
CAMERA_FPS = 60          # 60 instead of 120: allows up to ~16 ms exposure (dark room, projector only)
EXPOSURE_US = None          # None = auto, then locked by the colour calibration (not used with the red filter)

TRIGGER_SOURCE = "udp" if HARDWARE_MODE else "manual"
MOUSE_TEST_MODE = not HARDWARE_MODE

UDP_HOST = "0.0.0.0"
UDP_PORT = 5005

CALIBRATION_FILE = (
    Path(__file__).resolve().parent.parent / "calibration.json"
)
CRASH_LOG = Path(__file__).resolve().parent.parent / "crash.log"

HINT_COLOR = (255, 200, 60)
# Extra screen px around the projected camera preview that the detector ignores (the learned
# mapping can be ~10-20 px off, and the preview shows red things / the laser a second time).
PREVIEW_MARGIN = 40
EFFECT_TIME = 0.5


class CameraToScreen:
    """Camera px -> game screen px.

    Priority: calibration.json (laser homography) -> projected screen corners found by the colour
    calibration -> plain scaling."""

    def __init__(self, screen_size, calibrator=None, quad=None, camera_size=CAMERA_SIZE, H=None):
        self.screen_w, self.screen_h = screen_size
        self.camera_size = camera_size
        self.H = None
        self.source = "scale"
        if H is not None:
            self.H = H
            self.source = "learned from the game"
        elif calibrator is not None and calibrator.is_calibrated:
            scale = np.diag([self.screen_w / calibrator.screen_w, self.screen_h / calibrator.screen_h, 1.0])
            self.H = scale @ calibrator.H
            self.source = "calibration.json"
        elif quad is not None:
            dst = np.float32([[0, 0], [self.screen_w - 1, 0],
                              [self.screen_w - 1, self.screen_h - 1], [0, self.screen_h - 1]])
            self.H = cv2.getPerspectiveTransform(np.float32(quad), dst)
            self.source = "screen corners"

    def map(self, point):
        if self.H is not None:
            p = cv2.perspectiveTransform(np.float32([[point]]), self.H)[0, 0]
            x, y = float(p[0]), float(p[1])
        else:
            x = point[0] * self.screen_w / self.camera_size[0]
            y = point[1] * self.screen_h / self.camera_size[1]
        on_screen = 0 <= x < self.screen_w and 0 <= y < self.screen_h
        return (x, y), on_screen

    def unmap(self, point):
        """Screen px -> camera px."""
        if self.H is not None:
            p = cv2.perspectiveTransform(np.float32([[point]]), np.linalg.inv(self.H))[0, 0]
            return float(p[0]), float(p[1])
        return (point[0] * self.camera_size[0] / self.screen_w,
                point[1] * self.camera_size[1] / self.screen_h)

    def rect_to_camera(self, rect):
        x, y, w, h = rect
        return [self.unmap(p) for p in ((x, y), (x + w, y), (x + w, y + h), (x, y + h))]


def filter_mode():
    """True when a red filter sits on the camera (game/settings.py: CAMERA_FILTER)."""
    return CAMERA_FILTER == "red"


def make_detector(frame_size):
    """Game detector for the chosen camera set-up and projection palette (game/settings.py)."""
    if filter_mode():
        return RedFilterDetector(frame_size, confirm=LASER_CONFIRM_FRAMES)
    if BACKGROUND_STYLE in ("green_blue", "white"):
        return WhiteSceneDetector(frame_size)
    return RobustAutoSceneDetector(frame_size)


def preview_rect(screen_size):
    w = int(screen_size[0] * PREVIEW_WIDTH_FRACTION)
    h = int(w * CAMERA_SIZE[1] / CAMERA_SIZE[0])
    return pygame.Rect(screen_size[0] - w - 12, screen_size[1] - h - 12, w, h)


def exclusion_polys(detector, mapper, prev_rect, show_preview):
    """Camera areas the laser detector ignores: the HUD band (text) and the projected preview."""
    preview = mapper.rect_to_camera(prev_rect.inflate(2 * PREVIEW_MARGIN, 2 * PREVIEW_MARGIN))
    if not isinstance(detector, RobustAutoSceneDetector):
        return preview if show_preview else None
    polys = [mapper.rect_to_camera((0, 0, mapper.screen_w, HUD_HEIGHT + 20))]
    if show_preview:
        polys.append(preview)
    return polys


def make_preview(frame, laser_cam, rect):
    """Small camera image with the detected laser circled (green)."""
    small = cv2.resize(frame, (rect.w, rect.h), interpolation=cv2.INTER_AREA)
    if laser_cam is not None:
        sx, sy = rect.w / frame.shape[1], rect.h / frame.shape[0]
        cv2.circle(small, (int(laser_cam[0] * sx), int(laser_cam[1] * sy)), 9, (120, 230, 0), 2)  # BGR
    rgb = cv2.cvtColor(small, cv2.COLOR_BGR2RGB)
    return pygame.image.frombuffer(rgb.tobytes(), (rect.w, rect.h), "RGB").copy()


def make_filter_preview(frame, laser_cam, rect):
    """Preview for the red filter: the camera picture is almost black, so it is shown amplified and in
    GREEN-BLUE only (R = 0: a red preview would be seen by the camera and taken for a second laser)."""
    red = frame[..., 2] if frame.ndim == 3 else frame
    small = cv2.resize(red, (rect.w, rect.h), interpolation=cv2.INTER_AREA)
    g = np.clip(small.astype(np.int16) * 4, 0, 255).astype(np.uint8)
    rgb = np.zeros((rect.h, rect.w, 3), np.uint8)
    rgb[..., 1] = g
    rgb[..., 2] = g // 2
    if laser_cam is not None:
        sx, sy = rect.w / frame.shape[1], rect.h / frame.shape[0]
        cv2.circle(rgb, (int(laser_cam[0] * sx), int(laser_cam[1] * sy)), 9, (0, 255, 255), 2)
    return pygame.image.frombuffer(rgb.tobytes(), (rect.w, rect.h), "RGB").copy()


def blend(a, b, t):
    """Colour between a and b (both projection-safe, so the result is too)."""
    return tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(3))


def draw_effects(screen, effects, small_font, now):
    alive = []
    for effect in effects:
        age = (now - effect["t"]) / EFFECT_TIME
        if age >= 1.0:
            continue
        alive.append(effect)
        if effect["kind"] == "nolaser" and not HUD_TEXT_IN_ROUND:
            continue        # shown in the shot list on the camera stream page
        if effect["kind"] == "nolaser":
            # Inside the top HUD band (ignored by the detector): the shot came, the laser was not seen.
            text = small_font.render("SHOT - LASER NOT SEEN", True, blend(HUD_COLOR, PALETTE_BACKGROUND, age))
            screen.blit(text, text.get_rect(center=(screen.get_width() // 2, 38)))
            continue
        x, y = effect["pos"]
        if effect["kind"] == "hit":
            color = blend(PALETTE_OBJECT, PALETTE_BACKGROUND, age)
            radius = int(effect["radius"] * (1.0 + 0.8 * age))
            pygame.draw.circle(screen, color, (int(x), int(y)), radius, 3)
            text = small_font.render(f"+{effect['points']}", True, blend(EFFECT_TEXT_COLOR, PALETTE_BACKGROUND, age))
            screen.blit(text, text.get_rect(center=(int(x), int(y - effect["radius"] - 14 - 20 * age))))
        else:
            color = blend(MISS_COLOR, PALETTE_BACKGROUND, age)
            s = 8
            pygame.draw.line(screen, color, (x - s, y - s), (x + s, y + s), 2)
            pygame.draw.line(screen, color, (x - s, y + s), (x + s, y - s), 2)
    effects[:] = alive


def legacy_laser(frame):
    """Old red mask: used only when colour calibration failed (works on black areas only)."""
    mask = create_red_laser_mask(frame)
    return extract_laser_centroid(mask, min_area=2, max_area=500, open_iter=0)


def run_round(screen, clock, font, ui, calibrator, camera, player_name, trigger_options, state):
    """Plays one game. Returns (action, camera). action is "restart" or "quit".

    The timer starts at the first shot, not when the round opens.
    """
    screen_width, screen_height = screen.get_size()
    screen_size = (screen_width, screen_height)

    # No calibration screen: the detector learns colours from the game picture itself, and the
    # camera -> screen mapping comes from calibration.json or is learned while targets move.
    # (C = optional full colour calibration with two flashes.)
    detector = None            # created at the first camera frame (needs the real frame size)
    learner = HomographyLearner(screen_size)
    round_start = time.monotonic()

    show_preview = SHOW_CAMERA_PREVIEW and camera is not None
    prev_rect = preview_rect(screen_size)

    def setup(detector, H=None, set_roi=True):
        """Mapping + projected area + tell the detector to ignore the projected preview."""
        quad = getattr(getattr(detector, "model", None), "quad", None) if isinstance(detector, SceneDetector) and not isinstance(detector, AutoSceneDetector) else None
        mapper = CameraToScreen(screen_size, calibrator, quad, H=H)
        if isinstance(detector, (AutoSceneDetector, RedFilterDetector)) and mapper.H is not None and set_roi:
            detector.set_roi(mapper.rect_to_camera((0, 0, screen_width, screen_height)))
        if detector is not None and mapper.H is not None:
            detector.set_exclusion(exclusion_polys(detector, mapper, prev_rect, show_preview))
        return mapper

    # Camera -> screen calibration with projected dots: only when there is none yet (saved to
    # calibration.json and reused next time). K redoes it; a wrong one is noticed and redone.
    # Red filter: the exposure is measured once (fixed from then on), then the red-dot calibration
    # is mandatory because the camera cannot see targets to learn the mapping from.
    if camera is not None and filter_mode():
        state["locked"] = True            # no auto-exposure lock: the picture is black on purpose
        try:
            if not state.get("filter_tuned"):
                filter_setup.tune_exposure(screen, clock, camera, max_exposure_us=0.9e6 / CAMERA_FPS)
                state["filter_tuned"] = True
        except color_calibration.Aborted:
            return "quit", camera
    if camera is not None and not calibrator.is_calibrated:
        try:
            calibrate_screen(screen, clock, camera, calibrator, CALIBRATION_FILE, filter_mode=filter_mode())
        except color_calibration.Aborted:
            return "quit", camera
    if camera is not None and filter_mode() and not calibrator.is_calibrated:
        print("WARNING: red filter mode needs the screen calibration (calibration.json) to know where the "
              "laser points. It failed: press K to try again.")
    auto_recalibrated = False
    gate = LaserGate(confirm=LASER_CONFIRM_FRAMES, max_jump=0.2 * CAMERA_SIZE[0])   # old (colour) detectors only

    mapper = setup(detector)
    print("Camera -> screen mapping:", mapper.source)

    avoid = tuple(prev_rect.inflate(2 * PREVIEW_MARGIN + 20, 2 * PREVIEW_MARGIN + 20)) if show_preview else None
    target_manager = TargetManager(screen_size=screen_size, play_top=HUD_HEIGHT, avoid=avoid)
    scoring = Scoring()

    simulation = GameSimulation(
        target_manager,
        trigger_source=TRIGGER_SOURCE,
        trigger_options=trigger_options,
        player=player_name,
        camera_mode=camera is not None,
        hit_tolerance=FILTER_HIT_TOLERANCE if (camera is not None and filter_mode()) else 0.0,
    )
    simulation.start()

    timer_started = False
    start_time = 0
    game_over = False
    session_stopped = False
    session_summary = None
    matrix = None
    confirm_reset = False
    show_debug = False
    publisher = stream_share.FramePublisher()
    shot_log = []                 # last shots, for the stream page
    last_status = 0.0
    debug_surface = None
    laser_seen = False
    preview_surface = None
    last_poke = 0.0
    recalibrate = False
    errors = 0
    effects = []
    restart_rect = pygame.Rect(screen_width - 280, screen_height - 60, 240, 44)

    try:
        while True:
            delta_time = clock.tick(FPS) / 1000.0
            now = time.monotonic()

            if timer_started:
                elapsed_time = (pygame.time.get_ticks() - start_time) / 1000.0
            else:
                elapsed_time = 0.0

            remaining_time = max(0, GAME_DURATION - elapsed_time)

            if timer_started and remaining_time <= 0 and not game_over:
                game_over = True
                # Close the session now, so this game is already in the table.
                session_summary = simulation.stop()
                session_stopped = True

            # ---------------- camera
            if camera is not None:
                ok, frame, frame_time = camera.read()

                if ok and frame is not None:
                    try:
                        if detector is None:
                            detector = make_detector((frame.shape[1], frame.shape[0]))
                            mapper = setup(detector)

                        # Lock exposure + white balance once, quietly, after auto exposure settled.
                        if not state["locked"] and now - round_start > 2.0:
                            state["locked"] = True
                            try:
                                camera.lock_exposure(EXPOSURE_SCALE)
                            except Exception as error:
                                print("Camera exposure lock failed (game continues):", error)

                        scene_hit = None
                        result = None
                        if detector is not None:
                            result = detector.process(frame)
                            if getattr(detector, "too_bright", False) and state["locked"] and not state.get("warned"):
                                state["warned"] = True
                                if filter_mode():
                                    print(f"WARNING: the camera sees too much red in the (black) picture "
                                          f"(level {detector.bg_level or 0.0:.0f}). Is the red filter on the lens? "
                                          "Does the projector leak red (R = 0 should be black)? "
                                          "Press K to redo the exposure set-up.")
                                else:
                                    print(f"WARNING: camera too bright (background level {detector.bg_level or 0.0:.0f}). "
                                          "Lower EXPOSURE_SCALE in game/settings.py (e.g. 0.35).")
                            laser_cam = result.laser
                            if not filter_mode():
                                laser_cam = gate.update(result.laser)      # a laser must be seen in 2 frames
                            centers = [o.center for o in result.objects]
                            if not calibrator.is_calibrated and learner.add_observation(frame_time, centers):
                                mapper = setup(detector, learner.H, set_roi=learner.roi_ready)
                                print(f"Camera -> screen mapping learned (error {learner.error:.1f} px)")
                            elif calibrator.is_calibrated:
                                err = learner.check(frame_time, centers, lambda p: mapper.map(p)[0])
                                if err is not None and err > max(90.0, 0.06 * screen_width) and not auto_recalibrated:
                                    print(f"Calibration looks wrong (targets off by ~{err:.0f} px): recalibrating.")
                                    auto_recalibrated = True
                                    recalibrate = True
                            if laser_cam is not None:
                                if filter_mode():
                                    scene_hit = None          # no objects seen: the hit test uses screen coordinates
                                elif result.on_object and result.laser_object is not None:
                                    obj = result.objects[result.laser_object]
                                    obj_screen, _ = mapper.map(obj.center)
                                    scene_hit = SceneHit(True, obj_screen, result.laser_ratio,
                                                         mapping_reliable=mapper.H is not None)
                                else:
                                    scene_hit = SceneHit(False)
                            if show_debug:
                                rgb = (detector.debug_rgb() if filter_mode()
                                       else debug_image(result, detector.model.roi))
                                debug_surface = pygame.image.frombuffer(
                                    rgb.tobytes(), (rgb.shape[1], rgb.shape[0]), "RGB").copy()
                        else:
                            work = frame
                            if show_preview:
                                work = frame.copy()
                                pts = np.int32(np.round(mapper.rect_to_camera(prev_rect.inflate(2 * PREVIEW_MARGIN, 2 * PREVIEW_MARGIN))))
                                cv2.fillConvexPoly(work, pts, (0, 0, 0))
                            laser_cam = legacy_laser(work)

                        laser_seen = laser_cam is not None
                        # field diagnostics every 3 s: was the laser seen, why were red spots rejected
                        diag = state.setdefault("diag", {"t": now, "seen": 0, "frames": 0})
                        diag["frames"] += 1
                        diag["seen"] += int(laser_seen)
                        if now - diag["t"] >= 3.0 and detector is not None:
                            n_obj = len(result.objects) if result is not None else 0
                            print(f"[camera] {diag['frames']} frames, laser seen in {diag['seen']}, "
                                  f"targets seen now: {n_obj}, background level: "
                                  f"{getattr(detector, 'bg_level', None) or 0:.0f}, "
                                  f"rejected red spots: {dict(getattr(detector, 'reject_log', {}))}")
                            state["last_diag"] = {
                                "laser_rate": f"{diag['seen']}/{diag['frames']}",
                                "bg_level": round(getattr(detector, "bg_level", None) or 0),
                                "rejected": dict(getattr(detector, "reject_log", {})),
                            }
                            if hasattr(detector, "reject_log"):
                                detector.reject_log.clear()
                            state["diag"] = {"t": now, "seen": 0, "frames": 0}
                        seen_objects = getattr(result, "objects", None) or ()
                        publisher.maybe_publish(
                            frame, laser_cam, seen_objects,
                            text=f"LAZER {'VAR' if laser_seen else 'YOK'}",
                            boost=4.0 if filter_mode() else 1.0)
                        if laser_cam is not None:
                            screen_position, on_screen = mapper.map(laser_cam)
                            simulation.add_laser(frame_time, laser_cam, screen_position,
                                                 on_screen=on_screen, scene_hit=scene_hit)
                        if show_preview:
                            preview_surface = (make_filter_preview(frame, laser_cam, prev_rect) if filter_mode()
                                               else make_preview(frame, laser_cam, prev_rect))
                    except Exception:
                        # One bad frame must not close the game: report it and go on.
                        errors += 1
                        if errors <= 3:
                            print("Frame processing error (game continues):")
                            traceback.print_exc()

                elif camera.failed:
                    # No new frame yet is normal (read() returns ok=False). Only a dead camera is an error.
                    print("Camera stopped delivering frames.")
                    camera.release()
                    camera = None
                    detector = None

            # ---------------- input
            for event in pygame.event.get():

                if event.type == pygame.QUIT:
                    return "quit", camera

                if event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
                    return "quit", camera

                if event.type == pygame.KEYDOWN and event.key == pygame.K_d:
                    show_debug = not show_debug

                if event.type == pygame.KEYDOWN and event.key == pygame.K_k and camera is not None and not game_over:
                    recalibrate = True

                if event.type == pygame.KEYDOWN and event.key == pygame.K_v and camera is not None:
                    show_preview = not show_preview
                    if detector is not None:
                        detector.set_exclusion(exclusion_polys(detector, mapper, prev_rect, show_preview))

                if (event.type == pygame.KEYDOWN and event.key == pygame.K_c
                        and camera is not None and not game_over and filter_mode()):
                    print("C (colour calibration) is not used with the red filter. K = exposure + screen calibration.")
                elif (event.type == pygame.KEYDOWN and event.key == pygame.K_c
                        and camera is not None and not game_over):
                    try:
                        full = color_calibration.calibrate(screen, clock, camera, lock_exposure=False)
                    except color_calibration.Aborted:
                        return "quit", camera
                    if full is not None:
                        detector = full
                        mapper = setup(detector, learner.H, set_roi=learner.roi_ready)

                if game_over:
                    if event.type == pygame.KEYDOWN and event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                        return "restart", camera

                    if (
                        event.type == pygame.MOUSEBUTTONDOWN
                        and event.button == 1
                        and restart_rect.collidepoint(event.pos)
                    ):
                        return "restart", camera

                    # Score reset: R, then Y to confirm, N to cancel.
                    if event.type == pygame.KEYDOWN:
                        if event.key == pygame.K_r:
                            confirm_reset = True
                        elif event.key == pygame.K_y and confirm_reset:
                            archive_sessions(SESSION_DIR)
                            matrix = None
                            confirm_reset = False
                            print("Scores reset. Old sessions archived.")
                        elif event.key == pygame.K_n:
                            confirm_reset = False

                if (
                    not game_over
                    and camera is None
                    and event.type == pygame.MOUSEBUTTONDOWN
                    and event.button == 1
                ):
                    simulation.fire_mouse(event.pos)

                # SPACE = trigger, in every mode (also while the ESP32 is connected).
                if (
                    not game_over
                    and event.type == pygame.KEYDOWN
                    and event.key == pygame.K_SPACE
                ):
                    simulation.fire_keyboard()

            if recalibrate and camera is not None:
                recalibrate = False
                try:
                    if filter_mode():
                        filter_setup.tune_exposure(screen, clock, camera, max_exposure_us=0.9e6 / CAMERA_FPS)
                    if calibrate_screen(screen, clock, camera, calibrator, CALIBRATION_FILE,
                                        filter_mode=filter_mode()) is not None:
                        if isinstance(detector, (AutoSceneDetector, RedFilterDetector)):   # forget the old projected area
                            detector = make_detector(detector.model.frame_size)
                        mapper = setup(detector)
                        learner.reset_check()
                except color_calibration.Aborted:
                    return "quit", camera

            # ---------------- shots
            if not game_over:
                for shot, result in simulation.get_shots():

                    if not timer_started:
                        timer_started = True
                        start_time = pygame.time.get_ticks()
                        simulation.start_targets()

                    if result is None:
                        continue

                    if result.hit:
                        info = simulation.take_hit(shot.shot_id)

                        if info is not None:
                            target = info.target
                            scoring.register_hit(target, points=info.points)
                            effects.append({"kind": "hit", "t": now, "pos": target.get_position(),
                                            "radius": target.radius, "points": info.points})
                            simulation.remove_hit_target(target)

                    else:
                        scoring.register_miss()
                        if shot.screen_pos is not None:
                            effects.append({"kind": "miss", "t": now, "pos": shot.screen_pos})
                        else:
                            effects.append({"kind": "nolaser", "t": now, "pos": None})
                    shot_log.append(f"{time.strftime('%H:%M:%S')}  #{shot.shot_id} ({shot.source}): "
                                    f"{'VURDU' if result.hit else 'iska'}"
                                    f"{'' if shot.sample is not None else ' - lazer gorulmedi'}")
                    del shot_log[:-10]
                    print(f"Shot {shot.shot_id} ({shot.source}): "
                          f"{'HIT' if result.hit else 'miss'}"
                          f"{'' if shot.sample is not None else ' - laser not seen'}")

                simulation.update_targets(delta_time)

            if now - last_poke > 30.0:
                last_poke = now
                poke_screen_saver()

            # ---------------- draw
            learner.record_targets(time.monotonic(), [t.get_position() for t in target_manager.get_targets()])
            simulation.record_targets(time.monotonic())
            if now - last_status >= 0.25:
                last_status = now
                stream_share.publish_status(dict(
                    state.get("last_diag", {}),
                    player=player_name,
                    laser_seen=bool(laser_seen),
                    score=scoring.get_summary()["score"],
                    time_left=round(remaining_time) if timer_started else "ilk atisla baslar",
                    targets=len(target_manager.get_targets()),
                    trigger=TRIGGER_SOURCE,
                    shots=shot_log,
                    note="oyun bitti" if game_over else "",
                ))
            screen.fill(BACKGROUND_COLOR)

            if not game_over:
                target_manager.draw(screen)
                draw_effects(screen, effects, ui.small_font, now)

                ui.draw_hud(
                    screen,
                    scoring,
                    remaining_time,
                    duration=GAME_DURATION if timer_started else None,
                    multiplier=simulation.current_multiplier(),
                    laser_seen=laser_seen,
                )

                if show_preview and preview_surface is not None:
                    panel = debug_surface if (show_debug and debug_surface is not None) else preview_surface
                    screen.blit(pygame.transform.scale(panel, prev_rect.size), prev_rect.topleft)
                    pygame.draw.rect(screen, HUD_COLOR, prev_rect.inflate(4, 4), 2)
                elif show_debug and debug_surface is not None:
                    screen.blit(pygame.transform.scale(debug_surface, prev_rect.size), prev_rect.topleft)
            else:
                # Loaded once per game over, not every frame.
                if matrix is None:
                    matrix = score_matrix(load_sessions(SESSION_DIR))

                ui.draw_game_over(screen, scoring)

                draw_score_matrix(
                    screen, font, 60, screen_height // 2 + 170,
                    matrix, current_player=player_name
                )

                draw_button(screen, font, restart_rect, "New game (ENTER)")

                hint = (
                    "Reset all scores? Y = yes, N = no"
                    if confirm_reset
                    else "R = reset scores"
                )
                hint_surface = font.render(hint, True, HINT_COLOR)
                screen.blit(hint_surface, (screen_width - hint_surface.get_width() - 20, 20))

            pygame.display.flip()

    finally:
        if not session_stopped:
            session_summary = simulation.stop()
            session_stopped = True

        print("Game finished!")
        print(scoring.get_summary(), "best combo:", simulation.best_combo)

        if session_summary is not None:
            print("Session summary:", session_summary)


def keep_screen_awake():
    """The projector picture must never blank: no screen saver, no display power saving."""
    try:
        pygame.display.set_allow_screensaver(False)
    except Exception:
        pass
    if os.environ.get("DISPLAY") and shutil.which("xset"):      # X11 (Raspberry Pi OS with X)
        for args in (["s", "off"], ["s", "noblank"], ["-dpms"]):
            subprocess.run(["xset", *args], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)


def poke_screen_saver():
    """Called every ~30 s: resets the X11 idle timer (no-op elsewhere), in the background."""
    if os.environ.get("DISPLAY") and shutil.which("xset"):
        subprocess.Popen(["xset", "s", "reset"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def main():
    os.environ["SDL_VIDEO_ALLOW_SCREENSAVER"] = "0"
    pygame.init()
    keep_screen_awake()

    flags = pygame.FULLSCREEN if FULLSCREEN else 0
    screen = pygame.display.set_mode(
        (SCREEN_WIDTH, SCREEN_HEIGHT),
        flags
    )

    screen_width, screen_height = screen.get_size()
    screen_size = (screen_width, screen_height)

    print("Actual game screen size:", screen_size)

    pygame.display.set_caption("Virtual Shooting Simulator")

    clock = pygame.time.Clock()
    font = pygame.font.SysFont(None, 28)

    ui = GameUI(screen_size=screen_size)

    calibrator = HomographyCalibrator(screen_size)

    if CALIBRATION_FILE.exists():
        calibrator.load(str(CALIBRATION_FILE))

    print("Laser calibration (calibration.json):", calibrator.is_calibrated)

    camera = None

    try:
        # The camera is read in its own thread, so the game loop never waits for a frame.
        # The always-on stream program (tools/camera_stream.py) holds the camera while the game is
        # off. The lock tells it to let go; retry for a few seconds until it has.
        stream_share.acquire_game_lock()
        atexit.register(stream_share.release_game_lock)
        last_error = None
        for _ in range(16):
            try:
                camera = CameraReader(open_camera(
                    CAMERA_SOURCE,
                    size=CAMERA_SIZE,
                    fps=CAMERA_FPS,
                    exposure_us=FILTER_EXPOSURE_US if CAMERA_FILTER == "red" else EXPOSURE_US,
                    gain=FILTER_GAIN if CAMERA_FILTER == "red" else None,
                ), stream_boost=4.0 if CAMERA_FILTER == "red" else 1.0)
                break
            except Exception as error:
                last_error = error
                time.sleep(0.5)
        if camera is None:
            raise RuntimeError(last_error)
        if CAMERA_FILTER == "red":
            camera.set_manual(FILTER_EXPOSURE_US, FILTER_GAIN, FILTER_RED_GAIN)
        print("Camera started successfully (red filter mode)." if CAMERA_FILTER == "red"
              else "Camera started successfully.")

    except Exception as error:
        print(f"Camera could not be opened: {error}")
        print("Continuing without camera.")
        stream_share.release_game_lock()      # give the camera back to the stream program

    trigger_options = {}

    if TRIGGER_SOURCE == "udp":
        trigger_options = {
            "host": UDP_HOST,
            "port": UDP_PORT,
            "min_interval": TRIGGER_MIN_INTERVAL,
        }

    print("Trigger source:", TRIGGER_SOURCE)

    if TRIGGER_SOURCE == "udp":
        print(f"Listening for ESP32 triggers on UDP port {UDP_PORT}.")

    state = {"locked": False}   # exposure + white balance are locked once, in the first calibration

    try:
        while True:
            names = known_player_names(load_sessions(SESSION_DIR))
            player_name = ask_player_name(
                screen, clock, ui.title_font, font,
                screen_width, screen_height, names
            )

            if player_name is None:
                break

            print("Player:", player_name)

            action, camera = run_round(
                screen, clock, font, ui, calibrator,
                camera, player_name, trigger_options, state
            )

            if action != "restart":
                break

    finally:
        if camera is not None:
            camera.release()

        pygame.quit()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        CRASH_LOG.write_text(traceback.format_exc(), encoding="utf-8")
        traceback.print_exc()
        print(f"The game crashed. Details saved to {CRASH_LOG}")
        raise
