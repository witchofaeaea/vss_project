import pygame
import cv2
from pathlib import Path

from game.settings import (
    SCREEN_WIDTH,
    SCREEN_HEIGHT,
    FPS,
    FULLSCREEN,
    GAME_DURATION,
    BACKGROUND_COLOR
)
from game.target_manager import TargetManager
from game.scoring import Scoring
from game.ui import GameUI
from game.simulation import GameSimulation, SESSION_DIR
from game.name_input import ask_player_name
from game.camera_thread import CameraReader
from game.leaderboard_view import draw_button, draw_score_matrix

from vision.camera import open_camera
from vision.hsv_filter import create_red_laser_mask
from vision.blob_detector import extract_laser_centroid
from vision.calibration import HomographyCalibrator
from backend.session_reader import archive_sessions, known_player_names, load_sessions, score_matrix


# One switch for the real setup (Pi camera + ESP32 gun + projector).
# False = laptop test: webcam, mouse clicks or SPACE shoot.
HARDWARE_MODE = False

CAMERA_SOURCE = "picamera" if HARDWARE_MODE else "0"
CAMERA_SIZE = (1280, 720)
CAMERA_FPS = 120
EXPOSURE_US = 2000

TRIGGER_SOURCE = "udp" if HARDWARE_MODE else "manual"
MOUSE_TEST_MODE = not HARDWARE_MODE

UDP_HOST = "0.0.0.0"
UDP_PORT = 5005

CALIBRATION_FILE = (
    Path(__file__).resolve().parent.parent / "calibration.json"
)

HINT_COLOR = (255, 200, 60)


def run_round(screen, clock, font, ui, calibrator, calibrated, camera, player_name, trigger_options):
    """Plays one game. Returns (action, camera). action is "restart" or "quit".

    The timer starts at the first shot, not when the round opens.
    """
    screen_width, screen_height = screen.get_size()
    screen_size = (screen_width, screen_height)
    calibration_width = calibrator.screen_w
    calibration_height = calibrator.screen_h

    target_manager = TargetManager(screen_size=screen_size)
    scoring = Scoring()

    simulation = GameSimulation(
        target_manager,
        trigger_source=TRIGGER_SOURCE,
        trigger_options=trigger_options,
        player=player_name
    )
    simulation.start()

    timer_started = False
    start_time = 0
    game_over = False
    session_stopped = False
    session_summary = None
    matrix = None
    confirm_reset = False
    restart_rect = pygame.Rect(screen_width - 280, screen_height - 60, 240, 44)

    # Keep the last camera and mask images between frames, so the panels do not blink
    # when the game loop runs faster than the camera.
    camera_surface = None
    mask_surface = None

    try:
        while True:
            delta_time = clock.tick(FPS) / 1000.0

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

            current_laser_position = None

            if camera is not None:
                ok, frame, frame_time = camera.read()

                if ok and frame is not None:
                    laser_mask = create_red_laser_mask(frame)

                    centroid = extract_laser_centroid(
                        laser_mask,
                        min_area=2,
                        max_area=500,
                        open_iter=0
                    )

                    if centroid is not None:
                        cx, cy = centroid

                        if calibrated:
                            calibration_x, calibration_y = calibrator.transform(
                                centroid,
                                clamp=False
                            )

                            sx = (
                                calibration_x
                                * screen_width
                                / calibration_width
                            )

                            sy = (
                                calibration_y
                                * screen_height
                                / calibration_height
                            )

                            on_screen = (
                                0 <= calibration_x < calibration_width
                                and 0 <= calibration_y < calibration_height
                            )
                        else:
                            sx = cx * screen_width / CAMERA_SIZE[0]
                            sy = cy * screen_height / CAMERA_SIZE[1]

                            on_screen = (
                                0 <= sx < screen_width
                                and 0 <= sy < screen_height
                            )

                        screen_position = (sx, sy)

                        simulation.add_laser(
                            frame_time,
                            (cx, cy),
                            screen_position,
                            on_screen=on_screen
                        )

                        if on_screen:
                            current_laser_position = (
                                round(sx),
                                round(sy)
                            )

                        cv2.circle(
                            frame,
                            (round(cx), round(cy)),
                            8,
                            (0, 255, 0),
                            2
                        )

                    rgb_frame = cv2.cvtColor(
                        frame,
                        cv2.COLOR_BGR2RGB
                    )

                    camera_surface = pygame.image.frombuffer(
                        rgb_frame.tobytes(),
                        (rgb_frame.shape[1], rgb_frame.shape[0]),
                        "RGB"
                    ).copy()

                    rgb_mask = cv2.cvtColor(
                        laser_mask,
                        cv2.COLOR_GRAY2RGB
                    )

                    mask_surface = pygame.image.frombuffer(
                        rgb_mask.tobytes(),
                        (rgb_mask.shape[1], rgb_mask.shape[0]),
                        "RGB"
                    ).copy()

                elif camera.failed:
                    # No new frame yet is normal (read() returns ok=False). Only a dead camera is an error.
                    print("Camera stopped delivering frames.")
                    camera.release()
                    camera = None

            for event in pygame.event.get():

                if event.type == pygame.QUIT:
                    return "quit", camera

                if (
                    event.type == pygame.KEYDOWN
                    and event.key == pygame.K_ESCAPE
                ):
                    return "quit", camera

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
                    and MOUSE_TEST_MODE
                    and TRIGGER_SOURCE == "manual"
                    and event.type == pygame.MOUSEBUTTONDOWN
                    and event.button == 1
                ):
                    simulation.fire_mouse(event.pos)
                    print("Mouse test shot:", event.pos)

                if (
                    not game_over
                    and TRIGGER_SOURCE == "manual"
                    and event.type == pygame.KEYDOWN
                    and event.key == pygame.K_SPACE
                ):
                    simulation.fire()
                    print("Manual shot triggered.")

            if not game_over:
                for shot, result in simulation.get_shots():

                    if not timer_started:
                        timer_started = True
                        start_time = pygame.time.get_ticks()

                    if result is None:
                        continue

                    if result.hit:
                        hit_target = simulation.take_hit_target(
                            shot.shot_id
                        )

                        if hit_target is not None:
                            scoring.register_hit(hit_target)
                            simulation.remove_hit_target(hit_target)

                    else:
                        scoring.register_miss()

                simulation.update_targets(delta_time)

            screen.fill(BACKGROUND_COLOR)

            if not game_over:
                target_manager.draw(screen)

                ui.draw_hud(
                    screen,
                    scoring,
                    remaining_time
                )

                if not timer_started:
                    wait_surface = font.render("Shoot to start the timer", True, HINT_COLOR)
                    screen.blit(wait_surface, wait_surface.get_rect(center=(screen_width // 2, 130)))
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

            if camera_surface is not None:
                preview_width = min(400, screen_width // 3)
                preview_height = int(preview_width * 9 / 16)

                preview = pygame.transform.smoothscale(
                    camera_surface,
                    (preview_width, preview_height)
                )

                preview_x = screen_width - preview_width - 20
                preview_y = 45

                screen.blit(
                    preview,
                    (preview_x, preview_y)
                )

                preview_label = font.render(
                    "CAMERA PREVIEW",
                    True,
                    (255, 255, 255)
                )

                screen.blit(
                    preview_label,
                    (preview_x, 15)
                )

            if mask_surface is not None:
                mask_width = min(240, screen_width // 5)
                mask_height = int(mask_width * 9 / 16)

                mask_preview = pygame.transform.smoothscale(
                    mask_surface,
                    (mask_width, mask_height)
                )

                mask_x = screen_width - mask_width - 20
                mask_y = screen_height - mask_height - 25

                screen.blit(
                    mask_preview,
                    (mask_x, mask_y)
                )

                mask_label = font.render(
                    "LASER MASK",
                    True,
                    (255, 255, 255)
                )

                screen.blit(
                    mask_label,
                    (mask_x, mask_y - 28)
                )

            if current_laser_position is not None:
                status_text = "LASER DETECTED"
                status_color = (50, 220, 100)
            else:
                status_text = "LASER NOT DETECTED"
                status_color = (255, 80, 80)

            status_surface = font.render(
                status_text,
                True,
                status_color
            )

            screen.blit(
                status_surface,
                (screen_width - status_surface.get_width() - 20, 300)
            )

            pygame.display.flip()

    finally:
        if not session_stopped:
            session_summary = simulation.stop()
            session_stopped = True

        print("Game finished!")
        print(scoring.get_summary())

        if session_summary is not None:
            print("Session summary:", session_summary)


def main():
    pygame.init()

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

    calibrated = False

    if CALIBRATION_FILE.exists():
        calibrator.load(str(CALIBRATION_FILE))
        calibrated = calibrator.is_calibrated

    print("Calibration screen size:", (calibrator.screen_w, calibrator.screen_h))
    print("Calibration active:", calibrated)

    camera = None

    try:
        # The camera is read in its own thread, so the game loop never waits for a frame.
        camera = CameraReader(open_camera(
            CAMERA_SOURCE,
            size=CAMERA_SIZE,
            fps=CAMERA_FPS,
            exposure_us=EXPOSURE_US
        ))
        print("Camera started successfully.")

    except Exception as error:
        print(f"Camera could not be opened: {error}")
        print("Continuing without camera.")

    trigger_options = {}

    if TRIGGER_SOURCE == "udp":
        trigger_options = {
            "host": UDP_HOST,
            "port": UDP_PORT
        }

    print("Trigger source:", TRIGGER_SOURCE)
    print("Mouse test mode:", MOUSE_TEST_MODE)

    if TRIGGER_SOURCE == "udp":
        print(f"Listening for ESP32 triggers on UDP port {UDP_PORT}.")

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
                screen, clock, font, ui, calibrator, calibrated,
                camera, player_name, trigger_options
            )

            if action != "restart":
                break

    finally:
        if camera is not None:
            camera.release()

        pygame.quit()


if __name__ == "__main__":
    main()
