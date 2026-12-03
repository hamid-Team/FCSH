#!/usr/bin/env python3
"""Prepare a GYR2 replay file from a Pixhawk .BIN log.

Logs 247 and 283 proved that raw GYR2 sampling is NOT uniform: GYR2 averages
~430 Hz across a whole log but runs at ~838 Hz inside an active window,
because samples are dropped when the logger is busy. Feeding those samples
straight into the 400 Hz MRAC would integrate at the wrong dt and silently
bias every gain.

So: resample onto an exact 400 Hz grid with linear interpolation, which is
what makes the replay comparable to the Pixhawk reference running at
dt=0.0025 s.

Usage:
    replay_prepare.py LOG.bin OUT.txt --start 1522 --end 1586
    replay_prepare.py LOG.bin OUT.txt --auto      # find the best window
"""

import argparse
import math
import os
import sys

# parse_gyr2.py sits beside this file. Importing it by path keeps the script
# runnable from any working directory, and does not depend on sys.path.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from parse_gyr2 import decode, parse_fmt_block, records  # noqa: E402

TARGET_HZ = 400.0
# GYR2 full scale. Anything beyond this is a corrupt sample, not motion.
FULL_SCALE_RAD_S = 35.0  # ~2005 deg/s


def load_gyr2(path):
    data = open(path, "rb").read()
    fmts, hdr = parse_fmt_block(data)
    types = [t for t, v in fmts.items() if v[0] == "GYR2"]
    if not types:
        raise SystemExit("no GYR2 in this log")
    t = types[0]
    fmt, length = fmts[t][1], fmts[t][3]
    ts, gx = [], []
    rejected = 0
    for typ, payload in records(data, fmts, hdr):
        if typ != t:
            continue
        v = decode(fmt, payload)
        # GYR2 payload is TimeUS, GyrX, GyrY, GyrZ. The replay is of the ROLL
        # axis, so it reads GyrX at index 1 -- index 2 is GyrY. This script
        # read index 2 while naming it gx, which replayed pitch labelled roll.
        if len(v) < 2:
            continue
        if abs(v[1]) > FULL_SCALE_RAD_S:
            rejected += 1
            continue
        ts.append(v[0] / 1e6)
        gx.append(v[1])
    return ts, gx, rejected


def find_window(ts, gx, threshold_deg=25.0, min_sec=5.0):
    """Longest contiguous-ish run where the roll axis exceeds a threshold."""
    thr = math.radians(threshold_deg)
    t0 = ts[0]
    hot = [abs(v) > thr for v in gx]
    best = (0.0, 0.0, 0.0)
    i = 0
    n = len(ts)
    while i < n:
        if not hot[i]:
            i += 1
            continue
        j = i
        while j < n and (hot[j] or (j + 1 < n and hot[j + 1])):
            j += 1
        start, end = ts[i] - t0, ts[min(j, n - 1)] - t0
        if end - start > best[2] - best[0]:
            best = (start, end, end - start)
        i = j
    if best[2] < min_sec:
        # fall back: whole log with the hottest 10 s
        k = max(range(n), key=lambda q: abs(gx[q]))
        return max(0.0, ts[k] - t0 - 5), min(ts[-1] - t0, ts[k] - t0 + 5)
    return best[0], best[1]


def resample(ts, gx, start, end, hz=TARGET_HZ):
    """Linear interpolation onto an exact uniform grid."""
    t0 = ts[0]
    lo, hi = t0 + start, t0 + end
    idx = [i for i, t in enumerate(ts) if lo <= t <= hi]
    if len(idx) < 2:
        return [], []
    seg_t = [ts[i] for i in idx]
    seg_x = [gx[i] for i in idx]
    step = 1.0 / hz
    out_t, out_x = [], []
    t = seg_t[0]
    k = 0
    while t <= seg_t[-1] and k + 1 < len(seg_t):
        while k + 2 < len(seg_t) and seg_t[k + 1] < t:
            k += 1
        ta, tb = seg_t[k], seg_t[k + 1]
        fa, fb = seg_x[k], seg_x[k + 1]
        r = 0.0 if tb <= ta else (t - ta) / (tb - ta)
        out_t.append(t - seg_t[0])
        out_x.append(fa + (fb - fa) * r)
        t += step
    return out_t, out_x


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("log")
    ap.add_argument("out")
    ap.add_argument("--start", type=float, help="seconds from first sample")
    ap.add_argument("--end", type=float)
    ap.add_argument("--auto", action="store_true")
    ap.add_argument("--hz", type=float, default=TARGET_HZ)
    args = ap.parse_args()

    ts, gx, rejected = load_gyr2(args.log)
    if not ts:
        raise SystemExit("no GYR2 samples")
    dur = ts[-1] - ts[0]
    peak = max(abs(v) for v in gx)
    print(
        f"{args.log.split('/')[-1]}: {len(ts)} samples, {dur:.1f} s, "
        f"peak |GyrX| = {math.degrees(peak):.1f} deg/s "
        f"({peak:.3f} rad/s), rejected {rejected} corrupt"
    )

    if args.start is not None and args.end is not None:
        start, end = args.start, args.end
    elif args.auto:
        start, end = find_window(ts, gx)
        print(f"auto window: {start:.1f} .. {end:.1f} s")
    else:
        start, end = 0.0, dur

    # A rotation of ~3 rad/s cannot meaningfully drive a 400 Hz controller for
    # a 2.5 ms step... but the resampling is what matters here.
    rts, rxs = resample(ts, gx, start, end, args.hz)
    if not rts:
        raise SystemExit("window produced no samples")

    with open(args.out, "w") as f:
        f.write(f"# GYR2 replay from {args.log}\n")
        f.write(f"# window {start:.3f}..{end:.3f} s, resampled to {args.hz:.0f} Hz\n")
        f.write(f"# radius/s units: rad/s\n")
        f.write("# t_seconds gx_rad_s\n")
        for t, x in zip(rts, rxs):
            f.write(f"{t:.6f} {x:.9f}\n")

    pk = max(abs(v) for v in rxs)
    rms = math.sqrt(sum(v * v for v in rxs) / len(rxs))
    print(f"wrote {len(rts)} samples -> {args.out}")
    print(f"  span {rts[-1]:.2f} s at {args.hz:.0f} Hz")
    print(f"  peak {math.degrees(pk):.1f} deg/s  rms {math.degrees(rms):.1f} deg/s")


if __name__ == "__main__":
    main()
