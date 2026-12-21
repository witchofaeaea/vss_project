"""Red-filter hardware check: run this on the Pi BEFORE the game (projector off or showing the game).

    python -m tools.filter_check                  # Pi camera, window with live view
    python -m tools.filter_check --no-window      # no display, prints a report every second
    python -m tools.filter_check --source video.mp4 --no-window --seconds 5   # offline test

What it tells you
  * the camera picture must be BLACK without the laser: "background" below ~20, "peak" below ~60;
  * with the laser on the wall: "peak" must reach 255 and "laser seen" must be ~100 %;
  * rejected spots show what the detector ignored (glare, edges, ...).
Keys (window): q quit, [ / ] exposure -20 % / +20 %, g / G gain -0.5 / +0.5, r reset the learned background.
"""
import argparse
import time

import cv2
import numpy as np

from vision.camera import open_camera
from vision.filter_detector import RedFilterDetector


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", default="picamera", help='"picamera", camera index, or a video file')
    ap.add_argument("--size", default="1280x720")
    ap.add_argument("--fps", type=float, default=60.0)
    ap.add_argument("--exposure", type=float, default=6000.0, help="microseconds")
    ap.add_argument("--gain", type=float, default=1.0)
    ap.add_argument("--red-gain", type=float, default=1.5)
    ap.add_argument("--no-window", action="store_true")
    ap.add_argument("--seconds", type=float, default=0.0, help="stop after this many seconds (0 = until q)")
    args = ap.parse_args()

    w, h = (int(v) for v in args.size.lower().split("x"))
    camera = open_camera(args.source, size=(w, h), fps=args.fps,
                         exposure_us=int(args.exposure), gain=args.gain)
    exposure, gain = args.exposure, args.gain
    if camera.set_manual(exposure, gain, args.red_gain):
        print(f"Manual exposure {exposure:.0f} us, gain {gain:.1f}")
    else:
        print("This camera source has no manual exposure (file / webcam): using it as it is.")

    detector = None
    frames = seen = 0
    peak_max = 0
    start = report = time.monotonic()
    try:
        while True:
            ok, frame, t = camera.read()
            if not ok or frame is None:
                if args.source != "picamera" and not str(args.source).isdigit():
                    break                                # end of a video file
                continue
            if detector is None:
                detector = RedFilterDetector((frame.shape[1], frame.shape[0]))
            result = detector.process(frame)
            red = frame[..., 2] if frame.ndim == 3 else frame
            frames += 1
            seen += int(result.laser is not None)
            peak_max = max(peak_max, int(red.max()))

            now = time.monotonic()
            if now - report >= 1.0:
                print(f"background {detector.bg_level or 0:5.1f} | noise {detector._sigma:4.1f} | "
                      f"peak {peak_max:3d} | laser seen {100 * seen / max(frames, 1):3.0f} % | "
                      f"{frames / (now - report):4.1f} fps | rejected {dict(detector.reject_log)}")
                if detector.too_bright:
                    print("  -> the picture is not black: filter missing/wrong, projector leaks red, or exposure too high.")
                report, frames, seen, peak_max = now, 0, 0, 0
                detector.reject_log.clear()

            if not args.no_window:
                view = np.clip(red.astype(np.int16) * 4, 0, 255).astype(np.uint8)
                view = cv2.cvtColor(view, cv2.COLOR_GRAY2BGR)
                if result.laser is not None:
                    cv2.circle(view, (int(result.laser[0]), int(result.laser[1])), 14, (0, 255, 0), 2)
                cv2.putText(view, f"exp {exposure:.0f} us  gain {gain:.1f}  (view x4)", (10, 24),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 255), 2)
                cv2.imshow("red filter check", view)
                key = cv2.waitKey(1) & 0xFF
                if key == ord("q"):
                    break
                if key in (ord("["), ord("]"), ord("g"), ord("G")):
                    exposure = exposure * (0.8 if key == ord("[") else 1.2 if key == ord("]") else 1.0)
                    gain = max(1.0, gain + (-0.5 if key == ord("g") else 0.5 if key == ord("G") else 0.0))
                    camera.set_manual(exposure, gain, args.red_gain)
                if key == ord("r"):
                    detector.reset()
            if args.seconds and time.monotonic() - start >= args.seconds:
                break
    finally:
        if detector is not None and frames:
            print(f"(end) background {detector.bg_level or 0:5.1f} | peak {peak_max:3d} | "
                  f"laser seen {100 * seen / frames:3.0f} % of the last {frames} frames")
        camera.release()
        if not args.no_window:
            cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
