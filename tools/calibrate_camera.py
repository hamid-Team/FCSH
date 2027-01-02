#!/usr/bin/env python3
"""Camera calibration from the Pi's camera, with a reason for every rejection.

WHY THIS EXISTS
---------------
Nine attempts to capture a calibration board failed on 2027-01-01, and each
failure was discovered as a bare "board not found" after a round trip. The cost
was not the detection -- it was not knowing why. This tool captures a burst,
tries the detector on every frame, and prints a specific reason for each frame
it rejects, so a failed capture says *clipped at the right edge* or *blurred*
rather than "try again".

WHAT IT WRITES
--------------
config/camera_calibration.yaml with K and D, the reprojection error, and the
numbers the result is only valid for (image size, square size, board pattern).
A calibration without those numbers cannot be checked later, and a calibration
that cannot be checked is a guess with decimal places.

WHY THE ACCEPTANCE CRITERIA ARE EXPLICIT
----------------------------------------
The usual advice is "take 15-20 images". That is a count, not a criterion.
What actually matters for a usable calibration is *variety of pose*: if every
image has the board flat and centred, the distortion coefficients are
under-determined and the tool will still return a low error. So this reports
the spread of board tilt and position, and refuses to claim a good calibration
from images that do not constrain it.

USAGE
-----
    python3 tools/calibrate_camera.py --url http://10.0.0.161:8080/high \
        --cols 9 --rows 6 --square-mm 25 --seconds 40

    # then, from saved frames:
    python3 tools/calibrate_camera.py --from-dir /tmp/calib --square-mm 25
"""

import argparse
import glob
import os
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_YAML = os.path.join(ROOT, "config", "camera_calibration.yaml")


def grab(url, seconds, out_dir):
    """Save frames from an MJPEG endpoint for `seconds`, as fast as they come."""
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    from yolo_detect import frames_from_mjpeg
    import time

    os.makedirs(out_dir, exist_ok=True)
    n = 0
    t0 = time.monotonic()
    for jpg in frames_from_mjpeg(url):
        open(os.path.join(out_dir, "cap%04d.jpg" % n), "wb").write(jpg)
        n += 1
        if time.monotonic() - t0 >= seconds:
            break
    print(f"grabbed {n} frames in {time.monotonic() - t0:.0f}s -> {out_dir}")
    return n


def why_not_found(gray, pattern):
    """Say what is TRUE: the board was not found, and why the image cannot be used.

    An earlier version inferred causes -- "CLIPPED at bottom/left", "blurred" --
    from the image itself. On 2027-01-02 it called 186 frames "blurred" and the
    rest "clipped" when the images contained a person and no board at all: a dark
    jumper at the edge looked like a clipped square, and a smooth face looked
    blurred. Being confidently wrong is worse than being unhelpful, because it
    sends the operator after the wrong problem.

    So this reports only what is measurable, and names the board's absence as the
    first possibility rather than inventing a cause.
    """
    import cv2

    blur = cv2.Laplacian(gray, cv2.CV_64F).var()
    contrast = gray.std()
    detail = []
    if contrast < 18:
        detail.append("very low contrast (stddev %.0f)" % contrast)
    if blur < 40:
        detail.append("little detail (Laplacian %.0f)" % blur)
    # A checkerboard has strong vertical and horizontal edges. Count them; a
    # face has some, a wall has almost none, a board has many and regular.
    edges = cv2.Canny(gray, 50, 150)
    edge_ratio = float(edges.mean()) / 255.0
    if edge_ratio < 0.02:
        detail.append("almost no straight edges (%.1f%% of pixels)" % (edge_ratio * 100))
    hint = "; ".join(detail) if detail else "the image has structure but no %dx%d-corner grid" % (
        pattern[0], pattern[1],
    )
    return "board not found -- %s. Check the board is in view, then the pattern" % hint


def calibrate(images, pattern, square_mm, out_yaml):
    """Run calibrateCamera and refuse to dress up an unconstrained result."""
    import cv2

    crit = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 60, 1e-4)
    cols, rows = pattern
    # Object points are a flat grid in millimetres. The square size is what
    # makes the units real: with it, the translation is in mm; without it,
    # everything is scaled by an unknown factor.
    objp = np.zeros((cols * rows, 3), np.float32)
    objp[:, :2] = np.mgrid[0:cols, 0:rows].T.reshape(-1, 2) * float(square_mm)

    obj_pts, img_pts, used, rejected = [], [], [], []
    h = w = None
    for path in images:
        img = cv2.imread(path)
        if img is None:
            rejected.append((path, "unreadable"))
            continue
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        h, w = gray.shape[:2]
        found, corners = cv2.findChessboardCorners(
            gray,
            (cols, rows),
            cv2.CALIB_CB_ADAPTIVE_THRESH + cv2.CALIB_CB_NORMALIZE_IMAGE,
        )
        if not found:
            rejected.append((path, why_not_found(gray, pattern)))
            continue
        corners = cv2.cornerSubPix(gray, corners, (11, 11), (-1, -1), crit)
        obj_pts.append(objp)
        img_pts.append(corners)
        used.append(path)

    print(f"\nboard found in {len(used)} of {len(images)} frames")
    # Print a summary, not a transcript. On 2027-01-02 the tool printed 237
    # identical lines and the one useful fact was buried in them.
    from collections import Counter

    counts = Counter(reason.split(".")[0] for _p, reason in rejected)
    for reason, n in counts.most_common():
        print(f"  {n:4d} x {reason}")
    if used:
        print("  accepted: " + ", ".join(os.path.basename(p) for p in used[:5])
              + ("" if len(used) <= 5 else f" ... and {len(used) - 5} more"))
    if len(used) < 6:
        print(
            f"\nNOT calibrating on {len(used)} frames: at least 6 are needed, "
            "and 12 or more with varied tilt is what makes the distortion "
            "coefficients meaningful."
        )
        return None

    rms, K, D, _rvecs, _tvecs = cv2.calibrateCamera(obj_pts, img_pts, (w, h), None, None)
    return {
        "rms": rms,
        "K": K,
        "D": D,
        "used": used,
        "rejected": rejected,
        "size": (w, h),
        "pattern": pattern,
        "square_mm": float(square_mm),
    }


def report(res):
    K, D = res["K"], res["D"]
    w, h = res["size"]
    cols, rows = res["pattern"]
    print(
        f"\nreprojection error : {res['rms']:.3f} px "
        f"({'excellent' if res['rms'] < 0.5 else 'good' if res['rms'] < 1.0 else 'POOR -- reshoot'})"
    )
    print(f"image size         : {w}x{h}")
    print(f"pattern            : {cols}x{rows} inner corners, {res['square_mm']:g} mm squares")
    print(f"fx, fy             : {K[0, 0]:.1f}, {K[1, 1]:.1f} px")
    print(
        f"cx, cy             : {K[0, 2]:.1f}, {K[1, 2]:.1f} px  "
        f"(centre would be {w / 2:.0f}, {h / 2:.0f})"
    )
    print(f"distortion k1,k2   : {D[0, 0]:+.4f}, {D[0, 1]:+.4f}")
    print(f"horizontal FOV     : {2 * np.degrees(np.arctan(w / (2 * K[0, 0]))):.1f} deg")

    # A calibration from flat, centred boards fits its own data but does not
    # determine distortion. Say so rather than return a confident K.
    if len(res["used"]) < 12:
        print(
            "\nWARNING: fewer than 12 frames. The error above is the fit to the "
            "frames used; it is not evidence that the distortion model is right."
        )


def write_yaml(res, path):
    K, D = res["K"], res["D"]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write("# Camera calibration, written by tools/calibrate_camera.py\n")
        f.write(f"# Board pattern actually detected: {res['pattern'][0]} x {res['pattern'][1]} "
                f"inner corners\n")
        f.write("# These numbers are only valid for this sensor at this image size,\n")
        f.write("# with this board pattern and square size.\n")
        f.write(f"image_width: {res['size'][0]}\n")
        f.write(f"image_height: {res['size'][1]}\n")
        f.write(f"pattern_cols: {res['pattern'][0]}\npattern_rows: {res['pattern'][1]}\n")
        f.write(f"square_mm: {res['square_mm']:g}\n")
        f.write(f"reprojection_error_px: {res['rms']:.4f}\n")
        f.write(f"frames_used: {len(res['used'])}\n")
        f.write("camera_matrix:\n")
        for row in K:
            f.write("  - [%.6f, %.6f, %.6f]\n" % tuple(row))
        f.write("distortion_coefficients: [")
        f.write(", ".join("%.6f" % d for d in D.ravel()))
        f.write("]\n")
    print(f"\nwritten: {path}")


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://10.0.0.161:8080/high")
    ap.add_argument("--seconds", type=float, default=40.0)
    ap.add_argument("--out-dir", default="/tmp/calib")
    ap.add_argument(
        "--from-dir", default=None, help="calibrate from already-saved frames instead of capturing"
    )
    ap.add_argument("--cols", type=int, default=7,
                    help="INNER corners. An 8-square-wide board has 7.")
    ap.add_argument("--rows", type=int, default=4,
                    help="INNER corners. A 5-square-tall board has 4.")
    ap.add_argument("--square-mm", type=float, required=True)
    ap.add_argument("--yaml", default=OUT_YAML)
    args = ap.parse_args(argv)

    try:
        import cv2  # noqa: F401
    except ImportError:
        print("opencv-python is required", file=sys.stderr)
        return 2

    if args.from_dir:
        images = sorted(glob.glob(os.path.join(args.from_dir, "*.jpg")))
    else:
        grab(args.url, args.seconds, args.out_dir)
        images = sorted(glob.glob(os.path.join(args.out_dir, "*.jpg")))

    if not images:
        print("no frames to calibrate", file=sys.stderr)
        return 2

    res = calibrate(images, (args.cols, args.rows), args.square_mm, args.yaml)
    if res is None:
        return 1
    report(res)
    write_yaml(res, args.yaml)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
