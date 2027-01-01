#!/usr/bin/env python3
"""Pi Zero 2W + camera video stream over the LTE/VPN link -- a SEPARATE add-on.

The camera (a CSI Pi camera) provides a video feed. It is NOT the MAVLink link
and it is NOT OpenRAN; it rides the same LTE/VPN interface that
pi/router_pi.conf already uses for telemetry.

The BK-7670 is NOT a camera: it is the A7670 LTE modem handled by the router
side and has no role in this script.

WHY THIS USES picamera2 AND NOT OpenCV
--------------------------------------
The first version of this script opened the sensor with
``cv2.VideoCapture(0)``. On the Zero 2W with the current Pi kernel that fails
in a way that looks like success: ``isOpened()`` returns True, the backend
reports "V4L2", and then *every* ``read()`` fails with

    GStreamer warning: module v4l2src0 reported:
    Failed to allocate required memory.

so the capture thread never produced a frame and the HTTP handler, which sends
nothing until a frame exists, served a well-formed stream containing zero
bytes. A browser would sit on a blank page while the process looked healthy.
That is the same class of failure this project has already met once: a device
that stops delivering frames but is never asked to prove it is still doing so.

The camera is a libcamera/unicam device, and ``picamera2`` is the supported
path -- it is the same library ``pi/video_stream.py`` uses successfully.

THE GUARD THAT MATTERS
----------------------
The handler does not answer 200 until a frame exists. If no frame has been
captured it returns 503 and says so, so "the camera is not delivering" is
visible in the browser and in ``curl`` rather than being disguised as a
running stream. The capture thread also exits the process if frames stop
arriving, instead of leaving the last frame on screen forever.

Run on the Pi:
    python3 pi/camera_stream.py                # http://<pi-ip>:8080/

Then on the ground station open http://<pi-lte-ip>:8080/
"""

import argparse
import contextlib
import io
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# picamera2 is imported here but a missing one is NOT fatal at import time.
# The HTTP side of this script -- including the rule that a missing frame is a
# 503 and not an empty 200 -- must be testable on a machine with no camera,
# which is every machine except the Pi. main() refuses to run without the
# camera, so the failure is raised where it matters and not at import.
try:
    from picamera2 import Picamera2
    from picamera2.encoders import JpegEncoder
    from picamera2.outputs import FileOutput
except ImportError:  # pragma: no cover - present on the Pi, absent on a laptop
    Picamera2 = JpegEncoder = FileOutput = None

# Latest frame, plus how many have actually arrived. The count is what makes a
# stalled camera detectable; the bytes alone cannot distinguish "still" from
# "dead".
FRAME = {"jpeg": b"", "count": 0, "last": 0.0}
LOCK = threading.Lock()

# If no frame arrives for this long, the camera has stopped. Serving the last
# image would look exactly like a healthy stream of a motionless scene.
STALL_SECONDS = 5.0


class _Buffer(io.BufferedIOBase):
    """A file object picamera2 can write JPEGs into, as pi/video_stream.py does."""

    def write(self, data):
        with LOCK:
            FRAME["jpeg"] = bytes(data)
            FRAME["count"] += 1
            FRAME["last"] = time.monotonic()
        return len(data)


def start_camera(width, height, fps, quality=70):
    """Open the sensor through libcamera and start encoding JPEG into _Buffer.

    This raises if the camera cannot be configured, which is the honest
    outcome: a missing overlay or a loose ribbon must not be reported as a
    running stream."""
    if Picamera2 is None:
        raise SystemExit("picamera2 missing: sudo apt install -y python3-picamera2")
    cam = Picamera2()
    # The frame rate must be set ON THE SENSOR. A first version accepted --fps
    # and ignored it: the encoder ran at the sensor's own 28.7 fps while the
    # command line said 4, so a "light" profile was never light and a power
    # measurement taken from it was wrong. A flag that is parsed and then not
    # applied is worse than no flag, because it makes the run look controlled.
    cfg = cam.create_video_configuration(
        main={"size": (width, height), "format": "RGB888"},
        controls={"FrameRate": float(max(1, fps))},
    )
    cam.configure(cfg)
    cam.start_recording(JpegEncoder(q=quality), FileOutput(_Buffer()))
    return cam


def watchdog(cam):
    """Exit if frames stop. A silent stall must not look like a still image."""
    while True:
        time.sleep(1.0)
        with LOCK:
            last = FRAME["last"]
        if last and (time.monotonic() - last) > STALL_SECONDS:
            cam.stop()
            raise SystemExit(
                f"camera stopped delivering frames for more than {STALL_SECONDS:.0f} s"
            )


BOUNDARY = "frame"


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path == "/status":
            with LOCK:
                n, last = FRAME["count"], FRAME["last"]
            age = "never" if not last else f"{time.monotonic() - last:.1f}s ago"
            body = f"frames {n}, last {age}\n".encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path != "/":
            self.send_response(404)
            self.end_headers()
            return
        # Do not claim a stream exists until one does.
        with LOCK:
            first = FRAME["jpeg"]
        if not first:
            body = b"no frame captured yet: the camera is not delivering\n"
            self.send_response(503)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(200)
        self.send_header("Content-Type", f"multipart/x-mixed-replace; boundary={BOUNDARY}")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        sent = 0
        try:
            while True:
                with LOCK:
                    jpg, n = FRAME["jpeg"], FRAME["count"]
                # Send each frame once. Re-sending the same bytes would hold a
                # viewer's bandwidth for an image they already have.
                if jpg and n != sent:
                    sent = n
                    self.wfile.write(
                        (
                            f"--{BOUNDARY}\r\nContent-Type: image/jpeg\r\n"
                            f"Content-Length: {len(jpg)}\r\n\r\n"
                        ).encode()
                    )
                    self.wfile.write(jpg)
                    self.wfile.write(b"\r\n")
                time.sleep(0.02)
        except (BrokenPipeError, ConnectionResetError):
            return


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--width", type=int, default=640)
    ap.add_argument("--height", type=int, default=480)
    ap.add_argument("--fps", type=int, default=15)
    ap.add_argument("--quality", type=int, default=70)
    ap.add_argument("--port", type=int, default=8080)
    args = ap.parse_args()

    # Raise before binding: if the sensor is not there, say so and exit.
    cam = start_camera(args.width, args.height, args.fps, args.quality)

    # Wait briefly for the first frame so the startup log can report the truth.
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        with LOCK:
            if FRAME["count"]:
                break
        time.sleep(0.05)

    threading.Thread(target=watchdog, args=(cam,), daemon=True).start()
    srv = ThreadingHTTPServer(("0.0.0.0", args.port), Handler)
    with LOCK:
        got = FRAME["count"]
    print(
        f"camera stream on http://0.0.0.0:{args.port}/  "
        f"({args.width}x{args.height} @ {args.fps} fps, "
        f"{'first frame received' if got else 'NO FRAME YET -- see /status'})",
        flush=True,
    )
    with contextlib.suppress(KeyboardInterrupt):
        srv.serve_forever()


if __name__ == "__main__":
    main()
