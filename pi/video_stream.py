#!/usr/bin/env python3
"""Low-bandwidth video for the cellular link: JPEG frames, sized for LTE.

The parameters are not guesses. rc-bellergy/pxpi (MIT) streams at JPEG quality
15, 352x256, 4 frames per second over exactly this kind of link, and those
numbers are chosen for a narrow pipe rather than for a LAN. This is a
re-implementation for picamera2, because pxpi uses the `picamera` library that
was removed in Raspberry Pi OS Bookworm.

What it does
------------
* captures with picamera2 at a small size,
* re-encodes each frame as JPEG at a low quality,
* sends each frame as one UDP datagram ("<4-byte seq><jpeg>"), because for video
  on a lossy link a lost datagram is better than a head-of-line block,
* records the achieved frame rate and datagram size, which are the numbers the
  thesis needs for "what video can this link carry".

What it deliberately does not do
--------------------------------
No retransmission, no ACK, no control channel. Video must never compete with the
telemetry, which is why C2-over-video priority (the aquila idea) is noted as
future work rather than half-implemented here.

Usage on the Pi:
    python3 pi/video_stream.py --host 10.173.249.142 --port 5600 --fps 4
    python3 pi/video_stream.py --selftest        # no camera: synthesise frames
    python3 pi/video_stream.py --receive 5600    # on the ground station

--selftest exists so the encode-and-send path can be proven without a camera,
and it says clearly that the frames are synthetic.
"""

import argparse
import io
import socket
import struct
import sys
import time


def encode_jpeg(obj, quality):
    try:
        from PIL import Image
    except ImportError:
        return None
    buf = io.BytesIO()
    Image.fromarray(obj).save(buf, format="JPEG", quality=quality)
    return buf.getvalue()


def synthetic_frame(w, h, colour):
    """A plain coloured frame as a numpy array, for --selftest only."""
    try:
        import numpy as np
    except ImportError:
        return None
    a = np.zeros((h, w, 3), dtype=np.uint8)
    a[:, :, 0] = colour[0]
    a[:, :, 1] = colour[1]
    a[:, :, 2] = colour[2]
    return a


class Sender:
    def __init__(self, host, port, fps=4.0, quality=15, size=(352, 256)):
        self.addr = (host, port)
        self.period = 1.0 / max(0.5, fps)
        self.quality = quality
        self.size = size
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.seq = 0
        self.sent = 0
        self.bytes = 0
        self.t0 = None
        self.camera = None

    def open_camera(self):
        """picamera2 if available; raises with the reason if not."""
        try:
            from picamera2 import Picamera2
        except ImportError as e:
            raise RuntimeError(f"picamera2 not installed: {e}") from None
        cam = Picamera2()
        cfg = cam.create_video_configuration(main={"size": self.size, "format": "RGB888"})
        cam.configure(cfg)
        cam.start()
        self.camera = cam
        return cam

    def frame(self):
        """One frame as a numpy array, from the camera or synthesised."""
        if self.camera is not None:
            return self.camera.capture_array()
        return synthetic_frame(self.size[0], self.size[1], (30, 120, 200))

    def send_one(self, arr):
        jpg = encode_jpeg(arr, self.quality)
        if jpg is None:
            return False
        self.seq = (self.seq + 1) & 0xFFFFFFFF
        packet = struct.pack(">I", self.seq) + jpg
        try:
            self.sock.sendto(packet, self.addr)
        except OSError:
            return False
        self.sent += 1
        self.bytes += len(packet)
        return True

    def rate(self):
        if not self.t0 or self.sent == 0:
            return {"fps": 0.0, "kbit": 0.0, "frame_bytes": 0}
        dt = max(1e-6, time.time() - self.t0)
        return {
            "fps": self.sent / dt,
            "kbit": self.bytes * 8 / 1000.0 / dt,
            "frame_bytes": self.bytes // max(1, self.sent),
        }


def run_sender(a):
    s = Sender(a.host, a.port, a.fps, a.quality, (a.width, a.height))
    if a.selftest:
        print("SELFTEST: frames are synthetic, not from a camera")
    else:
        s.open_camera()
        print(f"camera open at {a.width}x{a.height}")
    print(f"sending to {a.host}:{a.port}  quality {a.quality}  fps {a.fps}")
    s.t0 = time.time()
    last = s.t0
    frames = 0
    try:
        while a.frames is None or frames < a.frames:
            start = time.time()
            arr = s.frame()
            if arr is not None and s.send_one(arr):
                frames += 1
            if time.time() - last >= 5:
                r = s.rate()
                print(f"  {r['fps']:.1f} fps, {r['kbit']:.0f} kbit/s, {r['frame_bytes']} B/frame")
                last = time.time()
            sleep = s.period - (time.time() - start)
            if sleep > 0:
                time.sleep(sleep)
    except KeyboardInterrupt:
        pass
    finally:
        if s.camera is not None:
            s.camera.stop()


def run_receiver(port):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind(("0.0.0.0", port))
    print(f"receiving on {port}")
    n = b = 0
    t0 = time.time()
    last = None
    try:
        while True:
            d, a = s.recvfrom(65535)
            if len(d) > 4:
                n += 1
                b += len(d)
                last = a[0]
            if time.time() - t0 >= 5:
                print(
                    f"  {n / (time.time() - t0):.1f} fps from {last}, "
                    f"{b * 8 / 1000 / (time.time() - t0):.0f} kbit/s"
                )
                n = b = 0
                t0 = time.time()
    except KeyboardInterrupt:
        pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="10.173.249.142")
    ap.add_argument("--port", type=int, default=5600)
    ap.add_argument("--fps", type=float, default=4.0)
    ap.add_argument("--quality", type=int, default=15)
    ap.add_argument("--width", type=int, default=352)
    ap.add_argument("--height", type=int, default=256)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--receive", type=int, metavar="PORT")
    ap.add_argument(
        "--frames",
        type=int,
        default=None,
        help="stop after N frames (for a bounded throughput test)",
    )
    a = ap.parse_args()
    if a.receive:
        return run_receiver(a.receive)
    try:
        run_sender(a)
    except RuntimeError as e:
        print(f"FAILED: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
