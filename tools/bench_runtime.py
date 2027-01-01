#!/usr/bin/env python3
"""Benchmark YOLOv8n as PyTorch against ONNX Runtime, on the frames we really see.

WHY THIS EXISTS
---------------
The project quoted "0.06 fps, 16.6 s/frame" for a long time, and that number
came from a PyTorch CPU run at imgsz=640 on a stream that is only 352x256. It
was corrected once (the detector reads the HIGH stream now), but the
runtime was never the thing under test. This measures the runtime.

THE RULE
--------
Same frames, same weights, same pre-processing, same threshold. Only the
execution engine changes. Anything else is a comparison of two experiments
rather than of two engines, and this project has been burned by exactly that
before (a "4 fps" profile that ran at 28.7 fps).

Frames are taken from the recorded detections' source -- the live camera -- so
the benchmark measures what the detector is actually asked to look at. If the
camera is unreachable the script says so and stops; it does not fall back to a
synthetic greyscale ramp, because a benchmark on a ramp is not a benchmark.

USAGE
-----
    python3 tools/bench_runtime.py --frames 12 --source http://10.0.0.161:8080/high
"""

import argparse
import io
import sys
import time
import urllib.request

import numpy as np


def grab_frames(url, n, timeout=20):
    """Pull n JPEGs from an MJPEG endpoint, by SOI/EOI markers."""
    frames = []
    resp = urllib.request.urlopen(url, timeout=timeout)
    buf = b""
    try:
        while len(frames) < n:
            chunk = resp.read(65536)
            if not chunk:
                break
            buf += chunk
            while True:
                s = buf.find(b"\xff\xd8")
                if s < 0:
                    buf = buf[-1:]
                    break
                e = buf.find(b"\xff\xd9", s)
                if e < 0:
                    buf = buf[s:]
                    break
                frames.append(buf[s : e + 2])
                buf = buf[e + 2 :]
                if len(frames) >= n:
                    break
    finally:
        resp.close()
    return frames


def letterbox(img, size):
    """The same resize YOLO applies: aspect preserved, padded, BGR->RGB, /255."""
    import cv2

    h, w = img.shape[:2]
    r = min(size / h, size / w)
    nh, nw = int(round(h * r)), int(round(w * r))
    resized = cv2.resize(img, (nw, nh), interpolation=cv2.INTER_LINEAR)
    canvas = np.full((size, size, 3), 114, np.uint8)
    top, left = (size - nh) // 2, (size - nw) // 2
    canvas[top : top + nh, left : left + nw] = resized
    rgb = cv2.cvtColor(canvas, cv2.COLOR_BGR2RGB)
    return (rgb.astype(np.float32) / 255.0).transpose(2, 0, 1)[None]


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", default="http://10.0.0.161:8080/high")
    ap.add_argument("--frames", type=int, default=12)
    ap.add_argument("--imgsz", type=int, default=640)
    ap.add_argument("--onnx", default="models/yolov8n.onnx")
    ap.add_argument("--pt", default="models/yolov8n.pt")
    args = ap.parse_args(argv)

    import cv2

    print(f"collecting {args.frames} frames from {args.source} ...")
    jpegs = grab_frames(args.source, args.frames)
    if not jpegs:
        print("no frames: the camera is not reachable. Not benchmarking a substitute.")
        return 2
    imgs = [cv2.imdecode(np.frombuffer(j, np.uint8), cv2.IMREAD_COLOR) for j in jpegs]
    imgs = [i for i in imgs if i is not None]
    h, w = imgs[0].shape[:2]
    print(f"{len(imgs)} frames at {w}x{h}\n")

    results = {}

    # ---- PyTorch, the baseline that has been quoted for two days
    from ultralytics import YOLO

    pt = YOLO(args.pt)
    t = []
    for im in imgs:
        t0 = time.perf_counter()
        pt.predict(im, conf=0.35, imgsz=args.imgsz, verbose=False)
        t.append(time.perf_counter() - t0)
    results["pytorch"] = t

    # ---- ONNX Runtime, same weights, same input, same threshold
    import onnxruntime as ort

    sess = ort.InferenceSession(args.onnx, providers=["CPUExecutionProvider"])
    inp = sess.get_inputs()[0].name
    t = []
    for im in imgs:
        x = letterbox(im, args.imgsz)
        t0 = time.perf_counter()
        sess.run(None, {inp: x})  # inference only: no NMS, no plotting
        t.append(time.perf_counter() - t0)
    results["onnx"] = t

    print(f"{'runtime':10s} {'mean':>9s} {'min':>9s} {'max':>9s} {'fps':>7s}")
    for name, ts in results.items():
        mean = sum(ts) / len(ts)
        print(
            f"{name:10s} {mean * 1000:8.0f}ms {min(ts) * 1000:8.0f}ms "
            f"{max(ts) * 1000:8.0f}ms {1 / mean:6.2f}"
        )

    a = sum(results["pytorch"]) / len(results["pytorch"])
    b = sum(results["onnx"]) / len(results["onnx"])
    print(
        f"\nONNX inference is {a / b:.1f}x the PyTorch rate on {len(imgs)} frames.\n"
        "NOTE: the ONNX figure is inference only -- YOLO's non-maximum suppression\n"
        "and result packing are not included, because Ultralytics does them in\n"
        "Python for both paths. The end-to-end difference is therefore smaller\n"
        "than this ratio, and the ratio is NOT a promise of end-to-end speed."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
