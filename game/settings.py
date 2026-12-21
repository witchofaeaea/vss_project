SCREEN_WIDTH = 1920
SCREEN_HEIGHT = 1080
FPS = 60
FULLSCREEN = True

GAME_DURATION = 60
INITIAL_TARGET_COUNT = 1
MAX_TARGET_COUNT = 5

TARGET_SIZE = 130   # diameter; was 70, then 100 (bigger targets, Dec 21, 2026)
TARGET_SPEED = 250

# --- Camera filter ------------------------------------------------------------------------
# "red":  a red-pass filter (red glass / red gel) sits in front of the camera lens. Everything the
#         projector shows has R = 0, so the camera sees a BLACK picture and the laser is the only
#         red light: vision/filter_detector.py. Targets are decided from screen coordinates
#         (camera -> screen homography from the red-dot calibration). Background and target colours
#         can be ANY colour with R = 0 (see the "filter" palette below).
#         The camera picture is almost black on purpose: that is what makes it work.
# "none": no filter. Colour based detection (vision/white_detector.py), needs the green/blue
#         palette and a camera that sees the picture.
CAMERA_FILTER = "red"

# Red filter: fixed camera settings (auto exposure cannot be used on an almost black picture).
# The game finds the exposure itself at the start (game/filter_setup.py) and only uses these
# numbers as the starting point / fallback.
FILTER_EXPOSURE_US = 6000          # microseconds (max ~16000 at 60 fps)
FILTER_GAIN = 1.0                  # analogue gain; raised automatically only above the max exposure
FILTER_RED_GAIN = 1.5              # white balance gain of the red channel (AWB is switched off)
FILTER_CAL_DOT = (150, 0, 0)       # calibration dots are RED: the only thing a red filter can see
FILTER_REFERENCE_RED = (120, 0, 0) # full-screen red used to set the exposure (camera level ~130)
LASER_CONFIRM_FRAMES = 2           # a laser must be seen in this many frames in a row (kills one-frame
                                   # flashes and sparkles; 1 = off, costs one camera frame of delay)
FILTER_HIT_TOLERANCE = 20          # px added around a target for the screen-coordinate hit test
                                   # (calibration error is typically 5-15 px)

# --- Projection palette -------------------------------------------------------------------
# BACKGROUND_STYLE picks the colour set AND the detector (game/main.py: make_detector):
#   "green_blue": green background, blue targets -> vision/white_detector.py (default)
#                 Every thing lives in its own camera channel: background = GREEN, target = BLUE,
#                 laser = RED. Background and targets have R = 0, so the laser is the only red.
#   "white":      white background, dark-blue targets (same detector). Tested Dec 20 2026 in the
#                 classroom: the Pi camera saw white as yellow-green with a lot of red, the laser
#                 was a faint dot -> do not use in a lit room.
#   "green":      old set, green background, cyan targets -> vision/robust_detector.py
# Rule for everything drawn during a round: red must never be higher than green
# (R <= G). Then any extra red the camera sees can only be the laser.
# Do not draw red/orange/yellow/pink/white during a round.
BACKGROUND_STYLE = "filter" if CAMERA_FILTER == "red" else "green_blue"

if BACKGROUND_STYLE == "filter":
    # Behind a red filter the camera cannot see any colour that has R = 0, so the palette is free
    # as long as R stays 0 in EVERY colour drawn during a round (red light would be taken for the
    # laser). Keep it medium bright: projectors with dynamic contrast blank very dark pictures.
    # TARGET_STYLE = number of the colour picture tried on the projector (Dec 21, 2026):
    #   1 teal bg + bright aqua (old)   2 teal bg + dark navy   3 teal bg + black
    #   4 teal bg + dark green          5 green bg + blue       6 green bg + dark navy
    # Dark targets: a bright target can leak a little red through the projector, the filtered camera
    # then sees it glow and a laser on it merges with the glow.
    TARGET_STYLE = 3
    PALETTE_BACKGROUND, PALETTE_OBJECT = {
        1: ((0, 60, 110), (0, 240, 200)),
        2: ((0, 60, 110), (0, 15, 55)),
        3: ((0, 60, 110), (0, 0, 0)),
        4: ((0, 60, 110), (0, 85, 25)),
        5: ((0, 140, 40), (0, 40, 220)),
        6: ((0, 140, 40), (0, 10, 70)),
    }[TARGET_STYLE]
    HUD_COLOR = (0, 235, 190)
    HUD_DIM = (0, 110, 110)
    LASER_OK_COLOR = (0, 255, 120)
    MISS_COLOR = (0, 150, 170)
    EFFECT_TEXT_COLOR = (0, 255, 220)
elif BACKGROUND_STYLE == "green_blue":
    PALETTE_BACKGROUND = (0, 140, 40)     # medium green (not dark: projectors dim on dark pictures)
    PALETTE_OBJECT = (0, 40, 220)         # blue targets: low green (shape), high blue (seed), R = 0
    # Text and marks are DARKER green than the background: a camera with a colour cast sees
    # bright green with extra red (classroom test), dark green can never look like the laser.
    HUD_COLOR = (0, 45, 10)               # dark green text/bars
    HUD_DIM = (0, 95, 25)
    LASER_OK_COLOR = (0, 20, 5)           # almost black = "LASER DETECTED" stands out
    MISS_COLOR = (0, 70, 20)
    EFFECT_TEXT_COLOR = (0, 55, 12)       # dark green "+300": no blue, never taken for a target
elif BACKGROUND_STYLE == "white":
    PALETTE_BACKGROUND = (230, 230, 230)  # white, a bit below 255 so the camera keeps some headroom
    PALETTE_OBJECT = (0, 40, 170)         # dark blue targets: low green (shape), R = 0 (laser stands out)
    HUD_COLOR = (0, 60, 140)              # dark blue text/bars (top band is ignored by the detector)
    HUD_DIM = (170, 185, 210)
    LASER_OK_COLOR = (0, 130, 60)
    MISS_COLOR = (60, 80, 110)
    EFFECT_TEXT_COLOR = (150, 170, 205)   # light "+300" text: never taken for a target
else:
    # Background NOT near-black on purpose: many projectors dim to black on an almost black picture.
    PALETTE_BACKGROUND = (0, 100, 45)     # medium-dark green
    PALETTE_OBJECT = (0, 215, 255)        # bright cyan (targets)
    HUD_COLOR = (0, 215, 90)              # light green text/bars
    HUD_DIM = (0, 70, 35)
    LASER_OK_COLOR = (0, 255, 100)
    MISS_COLOR = (0, 170, 70)
    EFFECT_TEXT_COLOR = HUD_COLOR

BACKGROUND_COLOR = PALETTE_BACKGROUND
TARGET_COLOR = PALETTE_OBJECT

if CAMERA_FILTER == "red":
    for _name in ("PALETTE_BACKGROUND", "PALETTE_OBJECT", "HUD_COLOR", "HUD_DIM", "LASER_OK_COLOR",
                  "MISS_COLOR", "EFFECT_TEXT_COLOR"):
        assert globals()[_name][0] == 0, (
            f"{_name} has a red component: with CAMERA_FILTER = 'red' every colour drawn during a "
            "round must have R = 0, otherwise the camera sees it and takes it for the laser.")

HUD_HEIGHT = 48                      # targets stay below this band

# Camera preview projected in the bottom-right corner (V key toggles). The detector ignores this
# area (it shows the laser a second time) and targets bounce off it.
SHOW_CAMERA_PREVIEW = False   # camera view is on the stream page (tools/camera_stream.py); V still toggles it
PREVIEW_WIDTH_FRACTION = 0.24

# --- Targets / levels ---------------------------------------------------------------------
TARGET_LIFETIME = 5.0                # seconds before a target escapes (combo breaks)
HITS_PER_LEVEL = 3
MAX_LEVEL = 8
LEVEL_RADIUS_STEP = 0.96             # radius x this per level (was 0.92: shrink slower)
MIN_TARGET_RADIUS = 44
LEVEL_SPEED_STEP = 1.1

# --- Scoring ------------------------------------------------------------------------------
HIT_SCORE = 100
MISS_SCORE = 0
# Laser distance from target centre / target radius -> multiplier (matches the drawn rings).
ZONE_EDGES = (0.33, 0.66)
ZONE_MULTIPLIERS = (3, 2, 1)
COMBO_STEP = 3                       # every 3 hits in a row: +1 multiplier
MAX_COMBO_MULTIPLIER = 4

# --- Camera / colour calibration ---------------------------------------------------------
# auto exposure x this, then locked. The background must not be near white in the camera
# (the game prints "camera too bright" otherwise -> lower this, e.g. 0.4).
EXPOSURE_SCALE = 0.45 if BACKGROUND_STYLE == "white" else 0.6
CALIBRATION_SETTLE_S = 1.2           # auto exposure settles on a game-like picture
CALIBRATION_SKIP_S = 0.5             # projector + camera delay after a colour change
CALIBRATION_FRAMES = 12

WHITE = (255, 255, 255)
GREEN = (50, 220, 100)
RED = (255, 60, 60)

# --- Trigger / shot matching --------------------------------------------------------------
# A shot uses the newest laser position at most this old (s). The Pi processes ~15-30 frames/s,
# so 0.1 s was often too short and real shots came out as "laser not seen".
SHOT_MAX_AGE = 0.3
# Pi-side minimum gap between two shots (s). The ESP32 already debounces (MIN_GAP_MS); network
# jitter can bring two real shots closer together, so this is kept small.
TRIGGER_MIN_INTERVAL = 0.08

# No text in the top band during a round (score, laser status, combo, "laser not seen"): it caused
# problems on the camera. All of it is on the camera stream page (port 8000). The time bar stays.
HUD_TEXT_IN_ROUND = False

# A shot also counts as a hit if the laser was on a target at any frame in this window (s) before
# the trigger arrived. The hand moves when the trigger is pulled and the camera frame used can be a
# few frames off; with big targets this turned near-centre shots into misses.
HIT_LOOKBACK_S = 0.35
