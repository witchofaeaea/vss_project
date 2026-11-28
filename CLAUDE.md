# VSS – Virtual Shooting Simulator (Capstone, Bahçeşehir Univ.)

Laser gun (ESP32) + projector + Raspberry Pi camera. The Pi detects the red laser spot, maps it to screen coordinates, and matches it with trigger events from the gun. Joint project: Computer Engineering (this repo) + Electrical-Electronics (EEE: gun, ESP32, PCB, power).

## Who does what (CE)

- **Hatice (repo owner):** blob detection / centroid (`vision/blob_detector.py`), homography calibration + smoothing (`vision/calibration.py`, `utils/smoothing.py`, `tools/calibrate.py`), trigger reception (`network/trigger_source.py`), backend (`backend/`: trigger↔laser sync, session/score logging, latency). Software part is done; only hardware tests/tuning remain.
- **Yaz:** frame acquisition (`vision/camera.py`) + HSV (`vision/hsv_filter.py`), HID / cursor (`vision/cursor_controller.py`), and game development (`game/`): target movement and management, collision detection, scoring, reaction time, and game UI.
- Don't rewrite the other person's modules without asking; suggest changes instead. Check who is using Claude before editing a file.

## Pipeline

```text
camera.read() -> hsv_filter.create_red_laser_mask() -> blob_detector.extract_laser_centroid()
    -> calibrator.transform(clamp=False) -> ShotService.add_laser(t, cam_pt, scr_pt, on_screen)
ESP32 --UDP "SHOT,id,millis"--> TriggerSource -> ShotService: ShotMatcher.match() -> evaluate_hit (game)
    -> SessionLogger (sessions/*.csv + *_summary.json) -> game reads ShotService.get_shots()
```

`demo/demo1.py` is the working reference for this whole loop (manual trigger = SPACE).

## Decisions (not visible in code)

- Laser is continuously on; trigger only marks the shot moment (agreed with EEE). A shot uses the latest laser sample before the trigger; older than `max_age` (0.1 s) → "laser not visible" (no position).
- Camera: Raspberry Pi camera, 120 fps (Picamera2). Not ESP32-CAM, not USB. `CAMERA_SOURCE = "0"` in the demo is only for laptop testing.
- Trigger wire format agreed with EEE: `SHOT,<shot_id>,<esp_millis>`, UDP port 5005. ESP may resend each shot 2–3 times; duplicates are dropped by `shot_id`. Serial is for development only.
- HID / cursor emulation stays a separate mode; the game should get coordinates directly from the backend.
- Hit evaluation uses unsmoothed, unclamped screen coordinates (`Shot.screen_pos`); smoothing is only for the cursor. Off-screen points get `on_screen=False` and `screen_pos = None` (never counted as an edge hit).
- `network_delay_ms` (from `esp_millis`) is delay versus the fastest packet (jitter), not absolute delay. Absolute delay needs a round-trip test with EEE.
- The game uses the actual display resolution and passes it to the target manager and UI. Calibration and game screen resolutions must match.

## Game mechanics

The game implementation is in the `game/` package.

- `game/main.py`: main Pygame game loop and integration with the camera, calibration, and game simulation.
- `game/settings.py`: game configuration, including screen settings, FPS, duration, target size, target speed, and scoring values.
- `game/target.py`: target creation, movement, direction changes, screen-boundary bouncing, and speed increase.
- `game/target_manager.py`: target spawning and removal, maximum target count, target positions, and difficulty progression.
- `game/collision.py`: circular collision detection between shot coordinates and targets.
- `game/scoring.py`: score, hits, misses, accuracy, and average reaction time.
- `game/simulation.py`: connects the game to `ShotService`, evaluates hits, and manages target-related shot results.
- `game/ui.py`: HUD and game-over screen.
- `game` receives shot results through the simulation/backend integration. It does not directly implement the UDP trigger receiver.
- Manual trigger and mouse test modes are available for laptop testing. Mouse test coordinates are screen coordinates; they are not camera measurements.
- The game can be tested without the physical gun, Raspberry Pi, or projector using the manual trigger and mouse test modes.

## Backend usage reference

The game should NOT independently implement trigger reception. It uses `backend.ShotService` through `GameSimulation`.

```python
from backend import HitResult, SessionLogger, ShotService

service = ShotService.create(
    "udp",
    trigger_options={"port": 5005},
    logger=SessionLogger("sessions", player="Ali")
)
service.start()

# Camera loop: add a laser sample for each valid detected frame.
service.add_laser(frame_time, centroid, (sx, sy), on_screen)

# Trigger events are matched with the latest valid laser sample.
for shot, result in service.get_shots():
    if shot.screen_pos is None:
        # No valid laser position: miss.
        pass
    else:
        x, y = shot.screen_pos

summary = service.stop()
```

- Two ways to score:
  1. `ShotService(..., evaluate_hit=fn)`: `fn(shot) -> HitResult(hit, score, target_id)`. It runs in the trigger thread, so it should be short and must not draw anything. Result is logged automatically.
  2. Evaluate in the game loop from `get_shots()`. Then the CSV has empty `hit/score` columns, so prefer the first approach if scores should appear in the session log.
- Use `"manual"` instead of `"udp"` to test without the gun. `service.trigger.fire()` creates one manual shot.
- The game window must use the same resolution as calibration. Otherwise, `screen_pos` does not line up with the targets.

## Testing

- Game tests are in:
  - `tests/test_collision.py`
  - `tests/test_scoring.py`
  - `tests/test_target.py`
  - `tests/test_target_manager.py`
- These tests cover collision detection, scoring, reaction time, target movement, boundary bouncing, speed limits, target spawning, and target management.
- Game logic tests should run without opening a Pygame window.
- Run the full test suite with:

```bash
python -m unittest discover -s tests -t .
```

- Latest full test run: 76 tests passed. A logged `evaluate_hit failed for shot 0: division by zero` warning appeared during the run even though the test suite finished with `OK`; investigate this separately.
- New code needs tests.

## Open work (hardware and performance)

- Run `tools/calibrate.py` on the projector and record the reprojection error.
- Tune `EXPOSURE_US` (start around 2000) and switch `CAMERA_SOURCE` to `"picamera"` for Raspberry Pi testing.
- The current game loop reads the camera while running at 60 FPS, although the planned camera rate is 120 FPS. A blocking `camera.read()` may affect game responsiveness. Consider moving camera acquisition and processing to a separate thread during hardware integration.
- Test HID cursor movement and clicking on Windows with display scaling set to 100%. Windows scaling such as 125% may cause calibration coordinates and `pyautogui` coordinates to differ. If needed, implement coordinate scaling.
- Test the HSV saturation and value thresholds with the actual Pi camera and laser. Higher thresholds may reduce false detections but can also lose the laser's bright, whitish center.
- Test latency against the <100 ms target. Check `frame_age_ms` and `network_delay_ms` in `sessions/*_summary.json`; tune `ShotMatcher(max_age, trigger_delay)` if shots land late or early.
- Physical hardware tests have not yet been completed.

## Working rules

- Current development environment: Windows laptop, PyCharm, Python 3.13.3.
- Tests: `python -m unittest discover -s tests -t .`. All tests must pass.
- Main branch is `master`. Everyone commits/pushes themselves from PyCharm: never push without asking.
- Commit messages in English, `feat:` / `fix:` / `refactor:` style. Printed messages and code comments in English.
- `sessions/` (session logs) is in `.gitignore`; don't commit logs.
- Milestones: Interim Report 1 (done) → Interim Report 2 (due Nov 30) → final presentation. Interim reports: each member writes only their own part, in English.