#!/usr/bin/env python3
"""Pi Zero 2W + camera video stream over the LTE/VPN link -- a SEPARATE add-on.

The camera (a CSI Pi camera, or a USB camera) provides a video feed. It is NOT
the MAVLink link and it is NOT OpenRAN; it rides the same LTE/VPN interface
that pi/router_pi.conf already uses for telemetry.

BK-7670 / OV7670 note: these are PARALLEL-interface (DVP) VGA sensors and
CANNOT be connected to the Pi Zero 2W camera port, which is CSI-2 (serial
differential lanes). A bare BK-7670 with header pins has no connector here and
no driver will make it appear; it works only behind a DVP-to-CSI bridge board
or a parallel-to-USB capture chip. On the Zero 2W the camera is a CSI sensor
that appears as /dev/video0 through libcamera. This script reads frames from
V4L2 with OpenCV and serves MJPEG over HTTP, so any browser on the ground
station can view it.

Run on the Pi:
    pip3 install opencv-python-headless
    python3 camera_stream.py                 # http://<pi-ip>:8080/

Then on the ground station open http://<pi-lte-ip>:8080/
"""

import argparse
import contextlib
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

try:
    import cv2
except ImportError:
    raise SystemExit("opencv missing: pip3 install opencv-python-headless") from None

FRAME = {"jpeg": b""}
LOCK = threading.Lock()


def capture(index, width, height, fps):
    """Grab and JPEG-encode frames. A camera that stops delivering frames is
    a hard error, not a silent stall: the streamer would otherwise serve the
    last good image forever and look healthy. -1 on OV7670 repeats the
    previous buffer, so a run of -1s is treated as a failure."""
    cap = cv2.VideoCapture(index)
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
    cap.set(cv2.CAP_PROP_FPS, fps)
    if not cap.isOpened():
        raise SystemExit(f"camera {index} did not open (check overlay / cabling)")
    period = 1.0 / max(1, fps)
    misses = 0
    MAX_MISSES = 50  # about 1 s at 50 ms between failed reads
    while True:
        ok, frame = cap.read()
        if not ok:
            misses += 1
            if misses >= MAX_MISSES:
                cap.release()
                raise SystemExit(
                    f"camera {index} stopped delivering frames ({misses} consecutive failed reads)"
                )
            time.sleep(0.05)
            continue
        misses = 0
        ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 70])
        if ok:
            with LOCK:
                FRAME["jpeg"] = buf.tobytes()
        time.sleep(period)


BOUNDARY = "frame"


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path != "/":
            self.send_response(404)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", f"multipart/x-mixed-replace; boundary={BOUNDARY}")
        self.end_headers()
        try:
            while True:
                with LOCK:
                    jpg = FRAME["jpeg"]
                if jpg:
                    self.wfile.write(
                        (
                            f"--{BOUNDARY}\r\nContent-Type: image/jpeg\r\n"
                            f"Content-Length: {len(jpg)}\r\n\r\n"
                        ).encode()
                    )
                    self.wfile.write(jpg)
                    self.wfile.write(b"\r\n")
                time.sleep(1.0 / 15)
        except (BrokenPipeError, ConnectionResetError):
            return


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--index", type=int, default=0)
    ap.add_argument("--width", type=int, default=640)
    ap.add_argument("--height", type=int, default=480)
    ap.add_argument("--fps", type=int, default=15)
    ap.add_argument("--port", type=int, default=8080)
    args = ap.parse_args()

    threading.Thread(
        target=capture, args=(args.index, args.width, args.height, args.fps), daemon=True
    ).start()
    srv = ThreadingHTTPServer(("0.0.0.0", args.port), Handler)
    print(f"camera stream on http://0.0.0.0:{args.port}/")
    with contextlib.suppress(KeyboardInterrupt):
        srv.serve_forever()


if __name__ == "__main__":
    main()
