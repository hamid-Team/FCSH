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
# Two streams from one sensor. The PI can only give the camera to one process
# (a second instance dies with "Camera __init__ sequence did not complete"), so
# a second resolution has to come from INSIDE this process.
#
#   high  - 640x480 q70, for the detector. Never sent over the radio.
#   low   - the size asked for on the command line, for the link.
#
# Keeping them separate is the whole point: the link budget and the detection
# budget are in opposition (88 kbit/s against an 82 kbit/s bearer), and a
# single stream cannot serve both.
FRAMES = {
    "high": {"jpeg": b"", "count": 0, "last": 0.0},
    "low": {"jpeg": b"", "count": 0, "last": 0.0},
}
LOCK = threading.Lock()
# NOTE: do not keep an alias like FRAME = FRAMES["low"] here. The dict above is
# built with the keys in order high, low -- but an alias taken at import time is
# fragile (a later edit reordering the literal silently rebinds it), and this
# exact mistake raised KeyError: 'low' on the first deployment. Read the slot
# explicitly instead.

# If no frame arrives for this long, the camera has stopped. Serving the last
# image would look exactly like a healthy stream of a motionless scene.
STALL_SECONDS = 5.0

# The detector's stream. 640x480 at quality 70 measured far better recall than
# the link stream on the same scene; see NOTES/OPEN_WORK.md, 2027-01-01.
HIGH_SIZE = (640, 480)
HIGH_QUALITY = 70


class _Buffer(io.BufferedIOBase):
    """A file object picamera2 can write JPEGs into, as pi/video_stream.py does.

    One buffer per stream, so the two encoders cannot overwrite each other's
    frame -- a shared slot would make the link show detector-sized images
    intermittently, which is the sort of fault that looks like a dropped frame.
    """

    def __init__(self, slot="low"):
        super().__init__()
        self.slot = slot

    def write(self, data):
        with LOCK:
            slot = FRAMES[self.slot]
            slot["jpeg"] = bytes(data)
            slot["count"] += 1
            slot["last"] = time.monotonic()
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
    # main -> the detector's frame; lores -> the link's frame. The sensor
    # delivers both in one pass, so this costs no extra capture time.
    cfg = cam.create_video_configuration(
        main={"size": HIGH_SIZE, "format": "RGB888"},
        # picamera2 requires the secondary stream to be YUV; the JPEG encoder
        # accepts it and converts. RGB888 here raises "lores stream must be YUV".
        lores={"size": (width, height), "format": "YUV420"},
        controls={"FrameRate": float(max(1, fps))},
    )
    cam.configure(cfg)
    cam.start_recording(JpegEncoder(q=HIGH_QUALITY), FileOutput(_Buffer("high")), name="main")
    cam.start_encoder(JpegEncoder(q=quality), FileOutput(_Buffer("low")), name="lores")
    return cam


def watchdog(cam):
    """Exit if frames stop. A silent stall must not look like a still image."""
    while True:
        time.sleep(1.0)
        with LOCK:
            # Both streams are watched: the detector's stalling while the link
            # runs would otherwise look healthy from `/`.
            low = FRAMES["low"]["last"]
            high = FRAMES["high"]["last"]
        now = time.monotonic()
        last = min([t for t in (low, high) if t] or [0.0])
        if last and (now - last) > STALL_SECONDS:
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
                n, last = FRAMES["low"]["count"], FRAMES["low"]["last"]
                hn, hlast = FRAMES["high"]["count"], FRAMES["high"]["last"]
            age = "never" if not last else f"{time.monotonic() - last:.1f}s ago"
            hage = "never" if not hlast else f"{time.monotonic() - hlast:.1f}s ago"
            body = f"frames {n}, last {age}\nhigh {hn}, last {hage}\n".encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        # "/" is the link stream (small, cheap); "/high" is the detector's.
        # Separate paths rather than a query string so a viewer cannot
        # accidentally pull the expensive one.
        if self.path not in ("/", "/high"):
            self.send_response(404)
            self.end_headers()
            return
        slot = "high" if self.path == "/high" else "low"
        # Do not claim a stream exists until one does.
        with LOCK:
            first = FRAMES[slot]["jpeg"]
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
                    jpg, n = FRAMES[slot]["jpeg"], FRAMES[slot]["count"]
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
            if FRAMES["low"]["count"] or FRAMES["high"]["count"]:
                break
        time.sleep(0.05)

    threading.Thread(target=watchdog, args=(cam,), daemon=True).start()
    srv = ThreadingHTTPServer(("0.0.0.0", args.port), Handler)
    with LOCK:
        got = FRAMES["low"]["count"]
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
