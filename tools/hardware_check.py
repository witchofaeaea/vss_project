"""First-run check for the real setup. Run from the project root on the Raspberry Pi:

    python -m tools.hardware_check --screen 1600x900

Checks, in order, and prints PASS / FAIL / WARN for each:
  1. Calibration file exists and was made for the same screen size as the game
  2. UDP trigger port is free (ESP32 messages can reach the game)
  3. Camera opens and delivers frames (about 120 fps expected)
  4. Laser is visible to the camera (aim the laser at the projection while it runs)

Nothing is written except a short console report. Stop with Ctrl+C.
"""
import argparse
import socket
import time
from pathlib import Path

from vision.blob_detector import extract_laser_centroid
from vision.calibration import HomographyCalibrator
from vision.camera import open_camera
from vision.hsv_filter import create_red_laser_mask

CALIBRATION_FILE = Path(__file__).resolve().parent.parent / "calibration.json"
UDP_PORT = 5005


def parse_size(text):
    w, h = text.lower().split("x")
    return int(w), int(h)


def report(status, label, detail=""):
    print(f"[{status}] {label}" + (f": {detail}" if detail else ""))
    return status != "FAIL"


def check_calibration(screen):
    if not CALIBRATION_FILE.exists():
        return report("FAIL", "calibration", f"{CALIBRATION_FILE.name} not found. Run tools.calibrate first.")
    calibrator = HomographyCalibrator(screen)
    calibrator.load(str(CALIBRATION_FILE))
    if not calibrator.is_calibrated:
        return report("FAIL", "calibration", "file exists but is not usable")
    if (calibrator.screen_w, calibrator.screen_h) != tuple(screen):
        return report("FAIL", "calibration",
                      f"made for {calibrator.screen_w}x{calibrator.screen_h}, game uses {screen[0]}x{screen[1]}")
    return report("PASS", "calibration", f"matches {screen[0]}x{screen[1]}")


def check_udp_port():
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("0.0.0.0", UDP_PORT))
        return report("PASS", "UDP port", f"{UDP_PORT} is free")
    except OSError as error:
        return report("FAIL", "UDP port", f"cannot bind {UDP_PORT}: {error}")
    finally:
        sock.close()


def check_camera(seconds):
    try:
        camera = open_camera("picamera", size=(1280, 720), fps=120.0, exposure_us=2000)
    except Exception as error:
        return report("FAIL", "camera", f"cannot open: {error}"), None
    frames = 0
    start = time.monotonic()
    try:
        while time.monotonic() - start < seconds:
            ok, frame, _ = camera.read()
            if ok and frame is not None:
                frames += 1
            else:
                time.sleep(0.001)
    finally:
        camera.release()
    fps = frames / seconds
    if frames == 0:
        return report("FAIL", "camera", "opened but no frames"), None
    status = "PASS" if fps >= 100 else "WARN"
    return report(status, "camera", f"{fps:.0f} fps (120 expected)"), fps


def check_laser(seconds):
    camera = open_camera("picamera", size=(1280, 720), fps=120.0, exposure_us=2000)
    seen = total = 0
    start = time.monotonic()
    print("Aim the laser at the projection now...")
    try:
        while time.monotonic() - start < seconds:
            ok, frame, _ = camera.read()
            if not ok or frame is None:
                time.sleep(0.001)
                continue
            total += 1
            centroid = extract_laser_centroid(create_red_laser_mask(frame), min_area=2, max_area=500, open_iter=0)
            if centroid is not None:
                seen += 1
    finally:
        camera.release()
    if total == 0:
        return report("FAIL", "laser", "no frames")
    share = 100.0 * seen / total
    if share >= 80:
        return report("PASS", "laser", f"seen in {share:.0f}% of frames")
    if share >= 30:
        return report("WARN", "laser", f"seen in {share:.0f}% of frames; check focus, exposure, laser position")
    return report("FAIL", "laser", f"seen in only {share:.0f}% of frames; check exposure and HSV thresholds")


def main() -> int:
    ap = argparse.ArgumentParser(description="VSS hardware first-run check")
    ap.add_argument("--screen", default="1600x900", type=parse_size, help="Game/projector resolution")
    ap.add_argument("--seconds", default=3.0, type=float, help="Seconds per camera test")
    args = ap.parse_args()

    results = [
        check_calibration(args.screen),
        check_udp_port(),
    ]
    cam_ok, _ = check_camera(args.seconds)
    results.append(cam_ok)
    if cam_ok:
        results.append(check_laser(args.seconds))

    print("ALL CHECKS PASSED" if all(results) else "SOME CHECKS FAILED. Fix the FAIL lines first.")
    return 0 if all(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
