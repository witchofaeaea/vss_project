# Virtual Shooting Simulator (VSS)

A low-cost laser shooting simulator. A battery-powered laser gun sends a trigger over Wi-Fi.
A camera on the Raspberry Pi watches the projected screen, finds the laser spot, maps it to
screen coordinates, and the game decides hit or miss.

Two detection modes exist:

| Mode | Setting | How it works |
|---|---|---|
| **Red filter** (current) | `CAMERA_FILTER = "red"` in `game/settings.py` | A red-pass filter on the camera lens. Only the red laser gets through, so the laser is easy to find. Targets are decided from screen coordinates. See `FILTRE_REHBERI.md`. |
| Scene (green/white) | `CAMERA_FILTER` other than `"red"` | Targets are blue on a green (default) or white background. Each pixel is classified as background, object or laser. |

## Repository layout

| Folder | Contents |
|---|---|
| `vision/` | Camera access, red-filter detector (`filter_detector.py`), robust laser picking (`robust_detector.py`), scene detectors (`scene_detector.py`, `white_detector.py`), homography calibration, camera stream publishing (`stream_share.py`) |
| `network/` | Trigger sources (UDP, serial, manual) and duplicate/debounce logic |
| `backend/` | ShotService, shot-to-laser matching, network delay estimate, session logging |
| `game/` | Pygame shooting game: name input, leaderboard, scoring, targets, UI, screen and colour calibration (`screen_calibration.py`, `color_calibration.py`, `filter_setup.py`, `auto_mapping.py`) |
| `tools/` | `calibrate.py`, `filter_check.py`, `hardware_check.py`, `camera_stream.py`, `install_stream_service.sh`, `reset_scores.py` |
| `utils/` | One Euro filter and smoothing |
| `demo/` | Integration prototype and cursor demo |
| `firmware/vss_gun/` | Gun firmware (ESP32-C3), see "Gun firmware" below |
| `tests/` | Unit tests (synthetic data, no hardware needed) |

## Software setup (Raspberry Pi)

Tested on Raspberry Pi 5 with Raspberry Pi OS (Trixie), Python 3.13.5.

```bash
sudo apt update
sudo apt install -y git python3-venv python3-opencv python3-numpy python3-pygame python3-serial python3-picamera2
git clone https://github.com/witchofaeaea/vss_project.git
cd vss_project
python3 -m venv --system-site-packages .venv
source .venv/bin/activate
pip install -r requirements.txt
```

`picamera2` must come from apt, not pip. Keep `--system-site-packages` so the venv sees it.
Do not install `picamera2` on Windows; it is Pi-only.

Run the unit tests (no hardware needed):

```bash
python -m unittest discover -s tests -t .
```

Check the camera:

```bash
rpicam-hello --list-cameras
```

## Hardware-related settings

| File | Setting | Note |
|---|---|---|
| `game/main.py` | `HARDWARE_MODE` | `False` = laptop/manual test. `True` for the real setup (UDP trigger, Pi camera). |
| `game/main.py` | `CAMERA_SOURCE` | `"picamera"` on the Pi |
| `game/main.py` | `UDP_PORT` | 5005, must match the gun firmware |
| `game/settings.py` | `SCREEN_WIDTH`, `SCREEN_HEIGHT` | Must match the projector/TV resolution (1920x1080) |
| `game/settings.py` | `FULLSCREEN` | `True` for the real setup, `False` for screenshots |
| `game/settings.py` | `CAMERA_FILTER` | `"red"` when the red-pass filter is on the lens |
| `game/settings.py` | `FILTER_EXPOSURE_US`, `FILTER_GAIN`, `FILTER_RED_GAIN` | Red-filter exposure and gain. Set once by the exposure set-up. |
| `game/settings.py` | `FILTER_HIT_TOLERANCE` | Extra pixels around a target for the hit test |
| `game/settings.py` | `LASER_CONFIRM_FRAMES` | Laser must be seen in this many frames in a row (default 2) |
| `game/settings.py` | `TARGET_SIZE` | Target diameter in pixels (currently 130) |
| `game/settings.py` | `BACKGROUND_STYLE` | Set automatically from `CAMERA_FILTER` |

Keys during a game (see `CLAUDE.md`): SPACE = trigger in every mode, V = camera view,
K = redo the red-filter exposure set-up, C = colour calibration before a round.

## Calibration

Screen calibration runs automatically before the first round (9 cyan dots, about 4 seconds).
It saves `calibration.json` in the repo root once. Press K in the game to redo it.

To run it by hand:

```bash
python -m tools.calibrate --camera picamera --screen 1920x1080
```

Useful options: `--exposure-us 2000`, `--fps 120`, `--grid 3`, `--samples 15`, `--no-verify`.

`calibration.json` is listed in `.gitignore` and must not be committed.

## Hardware checks before a game

Red-filter check (laser and camera, no game):

```bash
python -m tools.filter_check
```

Use `--no-window` on a headless Pi, or `--source video.mp4 --seconds 5` to test without a camera.

Camera stream to a laptop browser (always on, port 8000):

```bash
python -m tools.camera_stream --source picamera
```

Then open `http://vss-pi.local:8000` (or the Pi's IP address). To start it at boot, use
`tools/install_stream_service.sh`.

## Session report (success criteria)

After a game session, print the results for the hardware criteria (T-11, T-12, T-13):

```bash
python -m tools.success_report                       # newest session in sessions/
python -m tools.success_report sessions/session_X.csv  # a specific session
```

- **T-11 hits:** hits out of judged shots.
- **T-12 link:** missing shot ids (lost shots) and duplicate rows. Duplicates are expected (each shot is sent 3 times).
- **T-13 latency (target 100 ms):** network delay ESP32 to Pi (estimate, from clock sync) plus Pi processing time (measured). The camera frame age is not part of this sum.

The report needs `process_ms` in the session CSV, so run it with the current backend.

## Gun firmware (ESP32-C3 Super Mini)

Firmware: `firmware/vss_gun/vss_gun.ino` (the sketch that runs on the gun now).
Flash it with the Arduino IDE (board: ESP32C3 Dev Module, USB CDC On Boot enabled, 115200 baud).
Do not commit Wi-Fi credentials: the sketch uses placeholders (`WIFI_SIFRESI`) and must be edited on the
device side only.

Pins used by this firmware:

| Pin | Function |
|---|---|
| GPIO20 | Laser (on continuously) |
| GPIO1 | Trigger switch (pulls to GND when pressed) |
| GPIO6 | Status LED (blinks while connecting, flashes on each shot) |
| GPIO8 | Buzzer |

Message format sent to the Raspberry Pi over UDP:

```
SHOT,<shot_id>,<esp_millis>
```

The gun connects to a hotspot whose name contains the words set in the sketch (`ARANAN_BASLANGIC`,
`ARANAN_IC`) and sends to the fixed Pi address in `PI_IP`. Change these values for your own network.

## Wi-Fi notes

- Disable Wi-Fi power saving on the Pi, otherwise packets can stop after the first one:
  `sudo iw wlan0 set power_save off`
- For a stable setup, reserve the Pi's IP address in the router and set it as `PI_IP` in the firmware.

## Status

- Software: unit tests for the red-filter detector, scene detectors, auto mapping, screen
  calibration and game logic. Run `python -m unittest discover -s tests -t .` to check.
- Hardware: the red-filter mode is in use with the current gun and camera. Still open: real-laser hit
  rate, latency and battery runtime measurements.
