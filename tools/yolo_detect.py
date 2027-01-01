#!/usr/bin/env python3
"""Object detection on the ground station, frames from the Pi's camera.

WHY THIS IS SPLIT IN TWO
------------------------
The project's Pi Zero 2W cannot run a useful detector. Measured on that board
(2026-12-31), one 3x3 convolution layer at 128x96 with 32->64 channels takes
2.9 s, which is 75 M multiply-adds per second. YOLOv8n is about 8.7 G
multiply-adds per frame, so a single frame would take roughly 116 s -- two
minutes per frame -- on a board that also has only 184 MB of RAM free while the
camera stream runs. The same measurement is in NOTES/OPEN_WORK.md.

So the detector runs here, on the ground station, and the Pi only encodes and
sends JPEG frames -- which it does at 4 fps and a median of 88 kbit/s, measured
over 115 s.

TWO SOURCES, ONE INTERFACE
--------------------------
* MJPEG over HTTP: the camera already serving `pi/camera_stream.py`
  (http://<pi>:8080/). No code change on the Pi.
* UDP datagrams from `pi/video_stream.py`: "<4-byte seq><jpeg>", one frame per
  datagram. Kept because that path is the one sized for the cellular link.

WHAT THIS DOES NOT DO
---------------------
No control commands. It draws boxes and prints counts. A detector that can
command an aircraft is a different piece of work with different failure modes;
this is the perception half only, which is what can be measured today.

USAGE
-----
    python3 tools/yolo_detect.py --mjpeg http://10.0.0.161:8080/
    python3 tools/yolo_detect.py --udp 5600
    python3 tools/yolo_detect.py --mjpeg http://... --save out.jpg --frames 40

Requires ultralytics (and therefore torch). If it is missing the script says so
and exits; it does not fall back to a fake detector.
"""

import argparse
import io
import os
import socket
import struct
import sys
import time
import urllib.request

BOUNDARY_READ = 65536


def frames_from_mjpeg(url):
    """Yield JPEG bytes from a multipart/x-mixed-replace stream.

    Reads the body incrementally and slices out each JPEG between its SOI and
    EOI markers. The markers are the only framing that survives every camera
    server, so this works against pi/camera_stream.py without agreeing on a
    boundary string first.
    """
    resp = urllib.request.urlopen(url, timeout=10)
    buf = b""
    while True:
        chunk = resp.read(BOUNDARY_READ)
        if not chunk:
            return
        buf += chunk
        while True:
            start = buf.find(b"\xff\xd8")
            if start < 0:
                buf = buf[-1:]
                break
            end = buf.find(b"\xff\xd9", start)
            if end < 0:
                buf = buf[start:]
                break
            yield buf[start : end + 2]
            buf = buf[end + 2 :]


def frames_from_udp(port):
    """Yield JPEG bytes from pi/video_stream.py's "<4-byte seq><jpeg>" datagrams."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind(("0.0.0.0", port))
    last_seq = None
    try:
        while True:
            data, _addr = s.recvfrom(65535)
            if len(data) < 5:
                continue
            seq = struct.unpack(">I", data[:4])[0]
            # Report loss rather than hiding it: a detector fed every other
            # frame is not seeing the same world as the receiver counter says.
            if last_seq is not None and seq != last_seq + 1:
                print(f"  frame loss: seq {last_seq} -> {seq}", file=sys.stderr)
            last_seq = seq
            yield data[4:]
    finally:
        s.close()


def main(argv):
    ap = argparse.ArgumentParser()
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--mjpeg", metavar="URL", help="e.g. http://10.0.0.161:8080/")
    src.add_argument("--udp", metavar="PORT", type=int, help="port video_stream.py sends to")
    # Weights download on demand; point at models/ so the repo root stays clean.
    ap.add_argument("--model", default="models/yolov8n.pt")
    ap.add_argument(
        "--no-onnx",
        action="store_true",
        help="force the PyTorch path even when ONNX weights exist",
    )
    ap.add_argument("--conf", type=float, default=0.35)
    # Ultralytics default is 640, which UPSCALES this stream: the Pi sends
    # 352x256, so 640 costs ~4x the arithmetic for pixels that do not exist.
    # Measured on this laptop: 24.8 s/frame at 640 vs 5.2 s at 320 for the
    # same yolov8n weights. The default here matches the stream instead.
    ap.add_argument("--imgsz", type=int, default=320)
    ap.add_argument("--frames", type=int, default=0, help="stop after N frames (0 = forever)")
    ap.add_argument("--save", help="write the last annotated frame here")
    args = ap.parse_args(argv)

    try:
        from ultralytics import YOLO
    except ImportError:
        print(
            "ultralytics missing. Install it into the venv:\n"
            "  .venv/bin/pip install ultralytics\n"
            "No detector is substituted: an untested stand-in would report boxes "
            "that mean nothing.",
            file=sys.stderr,
        )
        return 2

    # gcs_modern owns the one letterbox/label/draw implementation. Importing it
    # also runs the Qt plugin fix it carries, which is harmless here. It sits
    # beside this file, which is not on sys.path when the CLI is run directly.
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import gcs_modern

    try:
        import cv2
        import numpy as np
    except ImportError:
        print("opencv-python and numpy are required", file=sys.stderr)
        return 2

    # ONE ENGINE, TWO CALLERS.
    # The GCS detector was moved onto ONNX Runtime (16.6 s -> 0.22 s per frame,
    # measured) while this CLI stayed on PyTorch. Two engines in one repository
    # is how a review concludes the fast path "is not connected" when it is: it
    # read this file. Both now share gcs_modern's helpers, so there is one
    # pre-processing, one label table and one drawing routine.
    engine = "pytorch"
    model = None
    sess = None
    onnx_path = args.model.rsplit(".", 1)[0] + ".onnx"
    if not args.no_onnx and os.path.exists(onnx_path):
        try:
            import onnxruntime as ort

            sess = ort.InferenceSession(onnx_path, providers=["CPUExecutionProvider"])
            engine = "onnx"
        except ImportError:
            print(
                "onnxruntime missing; falling back to PyTorch. Install with "
                ".venv/bin/pip install onnxruntime",
                file=sys.stderr,
            )
    if sess is None:
        model = YOLO(args.model)
        onnx_path = None

    source = frames_from_mjpeg(args.mjpeg) if args.mjpeg else frames_from_udp(args.udp)
    print(
        f"engine {engine}  model {onnx_path or args.model}  conf {args.conf}  "
        f"imgsz {args.imgsz}  source {args.mjpeg or f'udp:{args.udp}'}"
    )

    n = 0
    t_start = time.monotonic()
    infer_total = 0.0
    annotated = None
    for jpg in source:
        frame = cv2.imdecode(np.frombuffer(jpg, dtype=np.uint8), cv2.IMREAD_COLOR)
        if frame is None:
            continue
        t0 = time.monotonic()
        if engine == "onnx":
            # Same post-processing as the PyTorch path -- Ultralytics' own NMS --
            # so the two engines differ only in the convolution stack.
            import torch
            from ultralytics.utils.nms import non_max_suppression

            # The exported ONNX graph has a FIXED input size. Feeding it a
            # different --imgsz raises "Got invalid dimensions ... Expected 640"
            # -- which is precisely what happened on the first run of this path.
            # The graph's own shape is the truth; --imgsz is ignored with a note.
            fixed = sess.get_inputs()[0].shape[-1]
            if args.imgsz != fixed:
                print(
                    f"note: ONNX graph is fixed at {fixed} px; --imgsz {args.imgsz} ignored. "
                    f"Re-export with dynamic=True to vary it.",
                    file=sys.stderr,
                )
            x = gcs_modern._letterbox(frame, fixed)
            raw = sess.run(None, {sess.get_inputs()[0].name: x})[0]
            pred = non_max_suppression(
                torch.from_numpy(raw), args.conf, 0.45, max_det=100
            )[0]
            rows = pred.cpu().numpy() if pred is not None and len(pred) else []
            names = [gcs_modern.COCO_NAMES[int(r[5])] for r in rows]
            annotated = gcs_modern._draw(
                frame, rows, names, [float(r[4]) for r in rows]
            )
        else:
            result = model.predict(
                frame, conf=args.conf, imgsz=args.imgsz, verbose=False
            )[0]
            names = (
                [result.names[int(c)] for c in result.boxes.cls]
                if result.boxes
                else []
            )
            annotated = result.plot()
        infer_total += time.monotonic() - t0
        n += 1

        elapsed = time.monotonic() - t_start
        print(
            f"  frame {n:4d}  {len(names):2d} object(s)  "
            f"recv {n / elapsed:5.2f} fps  {1 / (infer_total / n):5.2f} fps end-to-end  "
            f"{', '.join(names) if names else '-'}"
        )

        if args.frames and n >= args.frames:
            break

    if annotated is not None and args.save:
        cv2.imwrite(args.save, annotated)
        print(f"saved annotated frame to {args.save}")
    if n:
        print(f"\n{n} frames, mean inference {infer_total / n * 1000:.0f} ms/frame")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
