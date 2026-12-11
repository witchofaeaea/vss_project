# Virtual Shooting Simulator (VSS)

A low-cost laser shooting simulator. A battery-powered laser gun sends a trigger over Wi-Fi.
A camera on the Raspberry Pi finds the laser spot on the projected screen, maps it to screen
coordinates and the game decides hit or miss.

## Repository layout

| Folder | Contents |
|---|---|
| `vision/` | Camera access, HSV red-laser mask, blob detection, homography calibration, cursor control |
| `network/` | Trigger sources (UDP, serial, manual) and duplicate/debounce logic |
| `backend/` | ShotService, shot-to-laser matching, network delay estimate, session logging |
| `game/` | Pygame shooting game, name input, leaderboard, score logic |
| `tools/` | `calibrate.py`, `hardware_check.py`, `reset_scores.py` |
| `utils/` | One Euro filter and smoothing |
| `demo/` | Integration prototype and cursor demo |
| `tests/` | Unit tests (synthetic data, no hardware needed) |

## Software setup (Raspberry Pi)

Tested on Raspberry Pi 5 with Raspberry Pi OS (Trixie), Python 3.13.5, Wayland.

```bash
sudo apt update
sudo apt install -y git python3-venv python3-opencv python3-numpy python3-pygame python3-serial python3-picamera2
git clone https://github.com/witchofaeaea/vss_project.git
cd vss_project
python3 -m venv --system-site-packages .venv
source .venv/bin/activate
```

`picamera2` must come from apt, not pip. Keep `--system-site-packages` so the venv sees it.

Run the unit tests (no hardware needed):

```bash
python -m unittest discover -s tests -t . 
```

Expected: 105 tests OK.

Check the camera:

```bash
rpicam-hello --list-cameras
```

## Hardware-related settings

| File | Setting | Note |
|---|---|---|
| `game/main.py` | `HARDWARE_MODE` | `False` = laptop/manual test. Set `True` only after calibration. |
| `game/settings.py` | `SCREEN_WIDTH`, `SCREEN_HEIGHT` | Must match the projector/TV resolution |
| `game/settings.py` | `FULLSCREEN` | `True` for the real setup, `False` for screenshots |
| `game/settings.py` | `TARGET_COLOR` | Avoid red: the laser mask would also detect red targets |
| `game/main.py` | `UDP_PORT` | 5005, must match the ESP32 firmware |
| `vision/hsv_filter.py` | `LOWER_RED*`, `UPPER_RED*` | Red laser thresholds, to be tuned with the real laser |

## Calibration

```bash
python -m tools.calibrate --camera picamera --screen 1920x1080
```

This creates `calibration.json`. Do not run the game in hardware mode before this file exists.

## Gun firmware (ESP32-C3 Super Mini)

Firmware is in `firmware/vss_gun/`. Flash it from a laptop with the Arduino IDE
(board: ESP32C3 Dev Module, USB CDC On Boot enabled). Do not commit Wi-Fi credentials.

Pins used by this firmware:

| Pin | Function |
|---|---|
| GPIO8 | Laser (on continuously) |
| GPIO10 | Trigger switch (pulls to GND when pressed) |
| GPIO5 | Status LED |

Message format sent to the Raspberry Pi over UDP:

```
SHOT,<shot_id>,<esp_millis>
```

Each shot is sent three times with the same `shot_id`. The receiver drops duplicates.
The firmware debounces the trigger (20 ms) and enforces a 250 ms minimum interval between shots.

## Wi-Fi notes

- Disable Wi-Fi power saving on the Pi, otherwise packets can stop after the first one:
  `sudo iw wlan0 set power_save off`
- The Pi is found over mDNS as `vss-pi.local`. If that fails, the firmware uses the fixed IP
  in its settings. Reserve the Pi IP in the router for a stable setup.

## Status

- Software: complete, 105 unit tests.
- Hardware: UDP trigger link tested on the bench. Still open: laser control in the Wi-Fi firmware
  (the laser was on in the earlier test code), calibration, real-laser hits, latency and battery runtime.
