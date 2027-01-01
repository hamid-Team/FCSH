#!/usr/bin/env python3
"""Generate a checkerboard for camera calibration, sized to a real screen.

WHY THE SIZE IS PARAMETERS AND NOT A DEFAULT
--------------------------------------------
A calibration needs to know how big a square is on the board. Get it wrong and
the intrinsics are wrong by the same factor, which corrupts every bearing that
depends on them. So the board is generated for a stated screen and square size,
and the numbers it was built with are written into the file name and printed.

A SCREEN IS NOT IDEAL, AND THE CODE SAYS SO
--------------------------------------------
A printed board on rigid card is flat. A screen is flat too -- but it emits
light, it has a pixel grid that can alias with the camera's, and it can be
tilted with the lid, which moves the plane from image to image. The mitigation
is to fill the screen, avoid moire by not using the smallest squares, and hold
the laptop still and flat. The residual error shows up in the reprojection
error, which the calibration reports rather than hides.

USAGE
-----
    python3 tools/make_checkerboard.py --screen-mm 476x268 --cols 9 --rows 6 \
        --square-mm 25 --out /tmp/checkerboard.png

Then open the PNG full-screen on that display, turn up the brightness, and hold
it in front of the camera.
"""

import argparse
import sys


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--screen-mm", default="476x268", help="physical size of the display, as WIDTHxHEIGHT in mm"
    )
    ap.add_argument(
        "--cols",
        type=int,
        default=7,
        help="INNER corners horizontally -- the SAME meaning OpenCV and "
        "tools/calibrate_camera.py use. An 8-square-wide board has 7. "
        "Squares drawn = this + 1.",
    )
    ap.add_argument(
        "--rows",
        type=int,
        default=4,
        help="INNER corners vertically -- a 5-square-tall board has 4.",
    )
    ap.add_argument("--square-mm", type=float, default=25.0)
    ap.add_argument("--out", default="/tmp/checkerboard.png")
    ap.add_argument(
        "--px",
        default=None,
        help="pixel resolution of the TARGET screen, WxH. Required for a "
        "phone: xrandr reports the laptop, not the phone.",
    )
    args = ap.parse_args(argv)

    try:
        from PIL import Image, ImageDraw
    except ImportError:
        print("PIL missing: .venv/bin/pip install pillow", file=sys.stderr)
        return 2

    sw, sh = (float(v) for v in args.screen_mm.lower().split("x"))
    # A screen is ~96 dpi-ish but the px/mm differs per axis on some panels;
    # scale each axis independently so a square is square in millimetres.
    import subprocess

    import re

    if args.px:
        pxw, pxh = (int(v) for v in args.px.lower().split("x"))
    else:
        res = subprocess.run(["xrandr"], capture_output=True, text=True).stdout
        pxw = pxh = None
    for line in [] if args.px else res.split("\n"):
        if " connected primary" in line:
            # "HDMI-1 connected primary 1680x1050+0+0 …" -- the geometry is not
            # at a fixed index because "primary" may or may not be present.
            m = re.search(r"\s(\d+)x(\d+)\+", line)
            if m:
                pxw, pxh = int(m.group(1)), int(m.group(2))
            break
    if pxw is None and not args.px:
        for line in res.split("\n"):
            if "*" in line:
                pxw, pxh = (int(v) for v in line.split()[0].split("x"))
                break
    if pxw is None:
        print("could not read the display resolution from xrandr", file=sys.stderr)
        return 2

    ppm_x = pxw / sw
    ppm_y = pxh / sh
    sq_px_x = args.square_mm * ppm_x
    sq_px_y = args.square_mm * ppm_y

    # inner corners + 1 = squares, consistently with OpenCV's convention
    sq_cols, sq_rows = args.cols + 1, args.rows + 1
    width = int(round(sq_cols * sq_px_x))
    height = int(round(sq_rows * sq_px_y))

    img = Image.new("L", (width, height), 255)
    d = ImageDraw.Draw(img)
    for r in range(sq_rows):
        for c in range(sq_cols):
            if (r + c) % 2 == 0:
                d.rectangle(
                    [
                        c * sq_px_x,
                        r * sq_px_y,
                        (c + 1) * sq_px_x,
                        (r + 1) * sq_px_y,
                    ],
                    fill=0,
                )
    img.save(args.out)

    print(
        f"display      : {pxw}x{pxh} px over {sw:.0f}x{sh:.0f} mm "
        f"({ppm_x:.2f} / {ppm_y:.2f} px per mm)"
    )
    print(f"board        : {sq_cols} x {sq_rows} squares")
    print(
        f"               -> {args.cols} x {args.rows} INNER CORNERS "
        f"(pass --cols {args.cols} --rows {args.rows} to calibrate_camera.py)"
    )
    print(f"square size  : {args.square_mm:.1f} mm")
    print(f"image        : {width}x{height} px -> {width / pxw * 100:.0f}% of screen width")
    print(f"written      : {args.out}")
    print("\nOpen it full-screen, brightness up, and hold the laptop flat.")
    print("The calibration must be told square size %.1f mm." % args.square_mm)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
