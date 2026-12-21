# VSS – Virtual Shooting Simulator (Capstone, Bahçeşehir Univ.)

Laser gun (ESP32) + projector + Raspberry Pi camera. The Pi detects the red laser spot, maps it to screen coordinates, and matches it with trigger events from the gun. Joint project: Computer Engineering (this repo) + Electrical-Electronics (EEE: gun, ESP32, PCB, power).

## Who does what (CE)

- **Hatice (repo owner):** blob detection / centroid (`vision/blob_detector.py`), homography calibration + smoothing (`vision/calibration.py`, `utils/smoothing.py`, `tools/calibrate.py`), trigger reception (`network/trigger_source.py`), backend (`backend/`: trigger↔laser sync, session/score logging, latency). Software part is done; only hardware tests/tuning remain.
- **Yaz:** frame acquisition (`vision/camera.py`) + HSV (`vision/hsv_filter.py`), HID / cursor (`vision/cursor_controller.py`), and game development (`game/`): target movement and management, collision detection, scoring, reaction time, and game UI.
- Don't rewrite the other person's modules without asking; suggest changes instead. Check who is using Claude before editing a file.

## Red filter mode (Dec 21, 2026) - default now

Problem: with the red glass on the camera the picture was black and the laser was "not detected" (the colour
detectors search for the laser only near targets they see in G/B; the filter hides all of that). Also glare was read as laser.

- `game/settings.py`: `CAMERA_FILTER = "red"` (default) | `"none"` (old colour pipeline, unchanged). In red mode every colour
  drawn in a round must have R = 0 (asserted at import); palette `"filter"` (teal background, aqua targets) - any R = 0 colours work.
- `vision/filter_detector.py` (`RedFilterDetector`, `LaserGate`): red channel only; background = max(spatial median, learned
  per-pixel background, frozen under the followed spot); core-size test on the raw red (glare), shape tests, track continuity,
  static spots lose against moving ones, a new laser must be seen in 2 frames (`LASER_CONFIRM_FRAMES`). No targets are detected:
  hits come from screen coordinates (`GameSimulation(camera_mode=True, hit_tolerance=FILTER_HIT_TOLERANCE)`, targets taken where
  they were when the camera saw the laser).
- `game/filter_setup.py`: fixed exposure measured once with a full-screen red (target camera level ~130); camera has
  `set_manual(exposure_us, gain, red_gain)` (Pi: AE + AWB off). No `lock_exposure` in red mode.
- `game/screen_calibration.py`: `filter_mode=True` draws RED dots (the only thing the filter passes) and searches the red channel
  (blur 5 so the tiny laser spot does not matter). Red is used only there. Calibration is mandatory (no auto-mapping without targets).
- Old (colour) detectors now also pass through `LaserGate` (2 frames in a row).
- Keys in red mode: K = exposure set-up + dot calibration, D = detector view (amplified red, candidates green), C unused.
- `tools/filter_check.py`: hardware check (background / peak / laser seen %), run on the Pi before the game.
- Tests: `tests/test_filter_detector.py`, `tests/test_filter_mode.py`, smoke tests for both modes (183 tests OK).
- NOT yet tested on real hardware. Known limit: a steady red spot inside the projected area (LED reflection) looks like a laser.

## Scene detection (Dec 2026, replaces the red mask in the game)

The red-only mask (`vision/hsv_filter.py`) worked only on black areas. The game now uses
`vision/scene_detector.py`, which classifies every camera pixel as BACKGROUND, OBJECT or LASER:

- During a round the projector shows only two colours with a zero red channel (`game/settings.py`:
  `PALETTE_BACKGROUND`, `PALETTE_OBJECT`). Never draw red/orange/yellow/white during a round.
- Default: NO calibration screen. `AutoSceneDetector` learns the projector->camera colour relation from
  the game picture every frame (objects = clearly cyan / high blue; per class a line R = a*G + c;
  laser = red above that line). Before the projected area is known it only searches near objects.
  `game/auto_mapping.py` learns the camera->screen homography from object <-> target positions while
  targets move (used when `calibration.json` is missing); then the projected area is known too.
  Exposure + white balance are locked quietly 2 s into the first round (x `EXPOSURE_SCALE`).
- Optional (C key): `game/color_calibration.py` projects each colour full screen (~2 s) and builds the
  per-pixel model (`SceneDetector`), slightly more accurate.
- SPACE = trigger in every mode (also with the UDP/ESP32 source); keyboard shots have negative ids.
- Screen saver / display power saving are disabled at start (`keep_screen_awake`), X11 idle timer reset every 30 s.
- Background is medium green (0,100,45), not near-black: projectors with dynamic contrast / auto iris /
  eco blank faded the whole picture to black on the old dark navy background (seen on video, Dec 2026).
- Screen: 1920x1080, FULLSCREEN = True (game/settings.py).
- Camera -> screen calibration (`game/screen_calibration.py`): if there is no calibration.json, the first
  round shows 9 cyan dots one by one (~4 s), finds each in the camera by comparing with a background-only
  image (blue channel), fits a homography and saves calibration.json. K redoes it. During play the mapping
  is checked against the moving targets; if it is off by > max(90 px, 6 % of width) it recalibrates once.
- Object vs background: nearest reference in green+blue. Laser: red above max(ref_bg, ref_obj).
- The projected area is found automatically; everything outside it is ignored. Its 4 corners give a
  camera->screen mapping when `calibration.json` is missing.
- Hits are decided in the camera image: laser on an object = hit, ring zone = laser distance from the
  object centre. Homography is only used to find which target that object is.
- Keys in game: SPACE shot, V camera preview, D debug view (classification), C full colour calibration.
- `hsv_filter.py` is still used by `tools/calibrate.py` (black screen) and as a fallback if colour
  calibration fails.

## Classroom test fix (Dec 20, 2026, evening)

- Crash: a shot with no laser position closed the game (`draw_effects` unpacked `pos=None`). Fixed;
  `tests/test_game_smoke.py` now runs the real loop with a fake camera and SPACE shots.
- White background failed in the classroom (camera saw white as yellow-green with a lot of red, the laser
  was a faint dot). New default `BACKGROUND_STYLE = "green_blue"`: background (0,140,40) = GREEN channel,
  targets (0,40,220) = BLUE channel, laser = RED channel. Same `WhiteSceneDetector`.
- Objects are found against the LOCAL background (quarter-size median), so projector hotspot,
  vignetting and a strong camera colour cast do not matter; unlit room pixels are ignored; a target must be
  a filled blob. Tests: `tests/test_green_blue_detector.py` (weak laser, lit room, lime cast, no core).
- `CAMERA_FPS` 120 -> 60 (longer exposure possible in the dark room).

## White background (Dec 20, 2026, EEE request: Ege)

- `game/settings.py`: `BACKGROUND_STYLE = "white"` (default) -> white background (230,230,230), dark-blue
  targets (0,40,170), dark-blue HUD. `"green"` restores the old palette + `RobustAutoSceneDetector`.
- New `vision/white_detector.py` (`WhiteSceneDetector`, subclass of `RobustAutoSceneDetector`, other
  modules untouched): object seeds = blue minus green, object shape = low green, each object filled with
  its convex hull; laser = red above max(bg line, object line) of R = a*G + c, or a saturated core
  brighter than the white background. Strong spots are never dropped as "static" (holding the laser
  still on the static start target used to disappear after 6 s). Prints a warning when the background
  is too bright in the camera (lower `EXPOSURE_SCALE`, default 0.45 on white).
- Rule for everything drawn in a round: R <= G. "+points" text uses the light `EFFECT_TEXT_COLOR`.
- Screen calibration dots are found by the change in GREEN (works on both palettes).
- Missed shots: `SHOT_MAX_AGE` 0.1 -> 0.3 s (Pi processes ~15-30 fps), Pi trigger `min_interval`
  0.25 -> 0.08 s (ESP already debounces; jitter dropped real shots). A shot without a laser position shows
  "SHOT - LASER NOT SEEN" in the HUD band and is printed in the terminal.
- `esp32/vss_gun/vss_gun.ino`: async WiFi scan (the blocking scan lost triggers), copies at 0/20/60 ms.
- Tests: `tests/test_white_detector.py`; `projection_sim.camera_view` got an `exposure` factor.

## Pipeline

```text
camera.read() -> SceneDetector.process() (laser + objects + laser-on-object)
    -> CameraToScreen.map() -> ShotService.add_laser(t, cam_pt, scr_pt, on_screen)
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

- Latest full test run: 120 tests passed (synthetic projector/camera tests in `tests/projection_sim.py`). A logged `evaluate_hit failed for shot 0: division by zero` warning appeared during the run even though the test suite finished with `OK`; investigate this separately.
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