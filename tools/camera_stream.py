#!/usr/bin/env python3
"""Always-on camera stream for the VSS project, separate from the game.

Open in a browser on any computer on the same Wi-Fi (hotspot):
    http://<Pi IP>:8000          e.g. http://172.20.10.11:8000
    http://vss-pi.local:8000     (works if the computer resolves .local names)

* Game not running: this program opens the camera itself and streams it.
* Game running (vision/stream_share.py lock): it closes the camera so the game can use it and
  shows the game's frames (laser and targets marked) plus the game's status
  (laser seen, targets, score, last shots). When the game ends it takes the camera back.

Run by hand:     python3 tools/camera_stream.py
Always on:       bash tools/install_stream_service.sh   (starts at boot, restarts if it crashes)
Test without Pi: python3 tools/camera_stream.py --source test
"""
import argparse
import json
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from vision import stream_share as share  # noqa: E402

PAGE = """<!doctype html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>VSS kamera</title>
<style>
 body{margin:0;background:#111;color:#eee;font-family:system-ui,sans-serif}
 header{padding:8px 14px;display:flex;gap:18px;flex-wrap:wrap;align-items:center;background:#1c1c1c}
 .big{font-size:22px;font-weight:700;padding:4px 12px;border-radius:6px}
 .ok{background:#1b7f3a}.no{background:#8a1c1c}.idle{background:#444}
 main{display:flex;gap:14px;padding:10px;flex-wrap:wrap}
 img{max-width:100%;height:auto;border:1px solid #333;background:#000}
 #side{min-width:240px;flex:1}
 table{border-collapse:collapse;width:100%} td{padding:3px 6px;border-bottom:1px solid #2a2a2a}
 .muted{color:#999;font-size:13px}
</style></head><body>
<header>
 <span id="laser" class="big idle">-</span>
 <span id="mode" class="muted"></span>
 <span id="info"></span>
</header>
<main>
 <div><img src="/stream" alt="kamera"></div>
 <div id="side">
  <h3>Durum</h3><table id="tbl"></table>
  <h3>Son atislar</h3><table id="shots"></table>
  <p class="muted">Sari artı = bulunan lazer, mavi daire = bulunan hedef (oyun acikken).</p>
 </div>
</main>
<script>
async function tick(){
 try{
  const s = await (await fetch('/status')).json();
  const L = document.getElementById('laser');
  if(!s.game){ L.textContent='OYUN KAPALI (ham kamera)'; L.className='big idle'; }
  else if(s.laser_seen){ L.textContent='LAZER ALGILANDI'; L.className='big ok'; }
  else { L.textContent='LAZER YOK'; L.className='big no'; }
  document.getElementById('mode').textContent = s.mode + ' | ' + s.fps.toFixed(1) + ' kare/sn yayin';
  const rows = [];
  const keys = {player:'Oyuncu', score:'Skor', time_left:'Kalan sure (sn)', targets:'Perdedeki hedef',
                laser_rate:'Lazer gorulen kare (son 3 sn)', bg_level:'Zemin seviyesi (kamera)',
                rejected:'Elenen kirmizi noktalar', trigger:'Tetik', note:'Not'};
  for(const k in keys){ if(s[k]!==undefined && s[k]!==null && s[k]!=='') rows.push('<tr><td>'+keys[k]+'</td><td>'+
      (typeof s[k]==='object'? JSON.stringify(s[k]) : s[k])+'</td></tr>'); }
  document.getElementById('tbl').innerHTML = rows.join('');
  document.getElementById('shots').innerHTML = (s.shots||[]).slice().reverse().map(x=>'<tr><td>'+x+'</td></tr>').join('');
  document.getElementById('info').textContent = s.ips ? ('Pi: ' + s.ips) : '';
 }catch(e){}
}
setInterval(tick, 500); tick();
</script></body></html>"""


def local_ips():
    try:
        out = subprocess.run(["hostname", "-I"], capture_output=True, text=True, timeout=2).stdout.split()
        return [ip for ip in out if ":" not in ip]
    except Exception:
        return [socket.gethostbyname(socket.gethostname())]


class TestCamera:
    """No hardware: moving dot on green, for testing the stream itself."""
    def __init__(self):
        self.t0 = time.monotonic()

    def read(self):
        time.sleep(1 / 15)
        t = time.monotonic() - self.t0
        img = np.zeros((540, 960, 3), np.uint8)
        img[:] = (40, 140, 0)
        cv2.circle(img, (int(480 + 300 * np.cos(t)), int(270 + 150 * np.sin(t))), 6, (0, 0, 255), -1)
        return True, img, time.monotonic()

    def release(self):
        pass


class Streamer:
    def __init__(self, source, size, fps):
        self.source, self.size, self.fps = source, size, fps
        self.cam = None
        self.jpeg = None
        self.mode = "baslatiliyor"
        self.cond = threading.Condition()
        self.sent_times = []
        self.game_mtime = 0.0
        self.stop = threading.Event()

    # ---------------------------------------------------------- camera
    def open_cam(self):
        if self.source == "test":
            return TestCamera()
        from vision.camera import open_camera
        return open_camera(self.source, size=self.size, fps=self.fps)

    def close_cam(self):
        if self.cam is not None:
            try:
                self.cam.release()
            except Exception:
                pass
            self.cam = None
            print("Kamera birakildi (oyun kullaniyor).", flush=True)

    def push(self, data: bytes):
        with self.cond:
            self.jpeg = data
            now = time.monotonic()
            self.sent_times = [t for t in self.sent_times if now - t < 2.0] + [now]
            self.cond.notify_all()

    @property
    def fps_now(self):
        now = time.monotonic()
        return len([t for t in self.sent_times if now - t < 2.0]) / 2.0

    def message(self, text):
        img = np.zeros((360, 640, 3), np.uint8)
        cv2.putText(img, text, (20, 180), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)
        self.push(cv2.imencode(".jpg", img)[1].tobytes())

    def run(self):
        last_try = 0.0
        frame_period = 1.0 / 12
        while not self.stop.is_set():
            if share.game_running():
                self.close_cam()
                self.mode = "oyun acik: oyunun goruntusu"
                try:
                    m = share.GAME_FRAME.stat().st_mtime
                    if m != self.game_mtime:
                        self.game_mtime = m
                        self.push(share.GAME_FRAME.read_bytes())
                    elif time.time() - m > 3.0:
                        self.mode = "oyun acik ama goruntu gondermiyor (kamera acildi mi? terminale bak)"
                        if time.monotonic() - getattr(self, "_last_msg", 0) > 1.0:
                            self._last_msg = time.monotonic()
                            self.message("Oyun acik, goruntu bekleniyor...")
                except OSError:
                    if time.monotonic() - getattr(self, "_last_msg", 0) > 1.0:
                        self._last_msg = time.monotonic()
                        self.message("Oyun acik, goruntu bekleniyor...")
                time.sleep(0.03)
                continue

            if self.cam is None:
                if time.monotonic() - last_try < 2.0:
                    time.sleep(0.1)
                    continue
                last_try = time.monotonic()
                try:
                    self.cam = self.open_cam()
                    print("Kamera acildi, yayin basladi.", flush=True)
                except Exception as e:
                    self.mode = f"kamera acilamadi: {e}"
                    self.message("Kamera acilamadi, 2 sn sonra tekrar...")
                    print(self.mode, flush=True)
                    continue
            self.mode = "oyun kapali: ham kamera"
            t0 = time.monotonic()
            try:
                ok, frame, _ = self.cam.read()
            except Exception:
                ok, frame = False, None
            if not ok or frame is None:
                self.close_cam()
                continue
            h, w = frame.shape[:2]
            small = cv2.resize(frame, (960, int(round(h * 960 / w))), interpolation=cv2.INTER_AREA)
            ok, buf = cv2.imencode(".jpg", small, [cv2.IMWRITE_JPEG_QUALITY, 75])
            if ok:
                self.push(buf.tobytes())
            rest = frame_period - (time.monotonic() - t0)
            if rest > 0:
                time.sleep(rest)

    def status(self):
        s = {"game": False, "mode": self.mode, "fps": self.fps_now, "ips": ", ".join(local_ips())}
        if share.game_running():
            s["game"] = True
            try:
                g = json.loads(share.GAME_STATUS.read_text())
                if time.time() - g.get("t", 0) < 3.0:
                    s.update(g)
                    s["game"] = True
                else:
                    s["note"] = "oyun durum gondermiyor (isim ekraninda olabilir)"
            except Exception:
                s["note"] = "oyun durumu okunamadi"
        return s


def make_handler(streamer: Streamer):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            if self.path in ("/", "/index.html"):
                body = PAGE.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif self.path.startswith("/status"):
                body = json.dumps(streamer.status()).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)
            elif self.path.startswith("/snapshot"):
                data = streamer.jpeg or b""
                self.send_response(200)
                self.send_header("Content-Type", "image/jpeg")
                self.end_headers()
                self.wfile.write(data)
            elif self.path.startswith("/stream"):
                self.send_response(200)
                self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                last = None
                try:
                    while True:
                        with streamer.cond:
                            streamer.cond.wait_for(lambda: streamer.jpeg is not last, timeout=2.0)
                            data = streamer.jpeg
                        if data is None or data is last:
                            continue
                        last = data
                        self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                                         + str(len(data)).encode() + b"\r\n\r\n" + data + b"\r\n")
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass
            else:
                self.send_error(404)
    return Handler


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--source", default="picamera", help='"picamera", camera index, video file or "test"')
    ap.add_argument("--width", type=int, default=1280)
    ap.add_argument("--height", type=int, default=720)
    ap.add_argument("--fps", type=float, default=30)
    args = ap.parse_args()

    streamer = Streamer(args.source, (args.width, args.height), args.fps)
    threading.Thread(target=streamer.run, daemon=True).start()
    server = ThreadingHTTPServer(("0.0.0.0", args.port), make_handler(streamer))
    server.daemon_threads = True
    print("Kamera yayini hazir. Ayni WiFi'deki bilgisayardan tarayicida ac:", flush=True)
    for ip in local_ips():
        print(f"    http://{ip}:{args.port}", flush=True)
    print(f"    http://{socket.gethostname()}.local:{args.port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        streamer.stop.set()
        streamer.close_cam()


if __name__ == "__main__":
    main()
