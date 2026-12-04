#!/usr/bin/env python3
"""Identify the roll-rate plant from a flight log: the gain k and lag tau.

Chapter 29, section 2 says the airframe model "has not been measured on this
airframe", and Appendix C section C.12 gives the method that would close it:
fit a first-order plant to a step response. This script does that fit on a
real ArduPilot DataFlash log, using the reader in parse_gyr2.py.

The model, from Appendix C:

    w(s)/delta(s) = k / (tau s + 1)

discretised by backward Euler and written as a difference equation:

    w[k] = a*w[k-1] + b*delta[k-1]
    a = tau/(tau+T),  b = kT/(tau+T)

so least squares over the samples recovers a and b, and

    tau = aT/(1-a),   k = b/(1-a)

WHAT THIS IS NOT. Appendix C warns that fitting closed-loop data naively is
biased: the estimator's own corrections sit between the command and the
measurement. A step flown by hand while the rate loop is closed is not the
same as an open-loop step. The script says so in its own output, and reports
its residual so the fit can be judged rather than trusted.

    ./identify_plant.py log.bin                      # auto window
    ./identify_plant.py log.bin --start 1522 --end 1540
    ./identify_plant.py log.bin --channel RATE       # RATE.R instead of GYR2

Exit codes: 0 fit reported, 1 no log or no usable window, 2 inconclusive fit.
"""

import argparse
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from parse_gyr2 import parse_fmt_block, records, decode  # noqa: E402

CONTROL_HZ = 400.0
DT = 1.0 / CONTROL_HZ


def _series(data, fmt_name, field_indices, scale=1.0):
    """Pull one message type out of a log as parallel lists.

    Returns (t_seconds, [column, ...]) where column i is field_indices[i].
    """
    fmts, hdr = parse_fmt_block(data)
    wanted = None
    for t, (name, fmt, cols, length) in fmts.items():
        if name == fmt_name:
            wanted = (t, fmt, cols, length)
            break
    if wanted is None:
        return [], []
    typ, fmt, cols, _ = wanted

    times, columns = [], [[] for _ in field_indices]
    for mtype, payload in records(data, fmts, hdr):
        if mtype != typ:
            continue
        try:
            v = decode(fmt, payload)
        except Exception:
            continue
        if len(v) <= max(field_indices):
            continue
        times.append(v[0] / 1e6)  # TimeUS -> s
        for i, idx in enumerate(field_indices):
            columns[i].append(v[idx] * scale)
    return times, columns


def load_roll_rate_and_input(path, channel="GYR2"):
    """Return (t, roll_rate, input) aligned by time.

    GYR2 gives the measured roll rate. The input is the rate setpoint, which
    is what the loop is tracking; if the log has RATE.R (desired) it is used,
    otherwise ATN.R (attitude desired roll) is a coarser substitute and the
    fit is reported as less reliable.
    """
    data = open(path, "rb").read()

    t_g, g = _series(data, "GYR2", [1])  # GyrX
    if not t_g:
        return None, None, None, "no GYR2 records in this log"

    t_r, r = _series(data, "RATE", [1])  # RATE.R (desired)
    if t_r:
        source = "RATE.R (rate setpoint)"
        t_i, inp = t_r, r
    else:
        t_a, a = _series(data, "ATT", [1])  # ATT.Roll (desired, deg)
        if not t_a:
            return None, None, None, "no RATE or ATT records to use as input"
        source = "ATT.Roll (attitude setpoint, coarse)"
        t_i, inp = t_a, [[math.radians(x) for x in a[0]]]

    return (t_g, g[0]), (t_i, inp[0]), source, None


def find_step(t_in, u_in, threshold):
    """Return (i0, i1): the window of the largest input step.

    i0 is the sample where the command jumps and i1 is where it comes back,
    or the end of the log if it never does. The window is what gets fitted:
    the onset, the response, and whatever steady state follows.
    """
    n = len(u_in)
    best = (0, 0, 0.0)

    i = 1
    while i < n:
        d = u_in[i] - u_in[i - 1]
        if abs(d) < threshold:
            i += 1
            continue

        # The command has stepped to u_in[i]. It stays "stepped" while it is
        # still near that level; it ends when it returns toward where it
        # started. The earlier version compared each sample to u_in[i]
        # itself, so the first sample after the step failed the test and the
        # window closed at zero length.
        plateau = u_in[i]
        level = u_in[i - 1]
        j = i
        while j + 1 < n and abs(u_in[j + 1] - plateau) < 0.5 * abs(d):
            j += 1
        span = t_in[j] - t_in[i]
        if span > best[2]:
            best = (i, j, span)
        # Continue from after this plateau, but never stall.
        i = max(j + 1, i + 1)

    return best[0], best[1]


def sample_at(t, v, query):
    """Linear interpolation of v at time query (t and query both sorted)."""
    if not t or not query:
        return None
    lo, hi = 0, len(t) - 1
    if query < t[0] or query > t[hi]:
        return None
    while lo < hi - 1:
        mid = (lo + hi) // 2
        if t[mid] <= query:
            lo = mid
        else:
            hi = mid
    ta, tb = t[lo], t[hi]
    va, vb = v[lo], v[hi]
    if tb <= ta:
        return va
    return va + (vb - va) * (query - ta) / (tb - ta)


def fit(t, w, u, t0, t1, min_samples=50):
    """Least squares for w[k] = a*w[k-1] + b*u[k-1] over [t0, t1]."""
    grid = []
    k = 0
    while True:
        tk = t0 + k * DT
        if tk > t1:
            break
        wv = sample_at(t, w, tk)
        uv = sample_at(t, u, tk)
        if wv is not None and uv is not None:
            grid.append((tk, wv, uv))
        k += 1

    if len(grid) < min_samples:
        return None

    # Regressors: previous w and previous u.
    s11 = s12 = s22 = y1 = y2 = 0.0
    rows = 0
    for i in range(1, len(grid)):
        x1 = grid[i - 1][1]
        x2 = grid[i - 1][2]
        y = grid[i][1]
        s11 += x1 * x1
        s12 += x1 * x2
        s22 += x2 * x2
        y1 += x1 * y
        y2 += x2 * y
        rows += 1

    det = s11 * s22 - s12 * s12
    if abs(det) < 1e-18:
        return None
    a = (y1 * s22 - y2 * s12) / det
    b = (y2 * s11 - y1 * s12) / det

    if abs(1.0 - a) < 1e-9:
        return None

    tau = a * DT / (1.0 - a)
    gain = b / (1.0 - a)

    # Residual, as a fraction of the signal's own spread.
    err = 0.0
    spread = 0.0
    mean_w = sum(g[1] for g in grid) / len(grid)
    for i in range(1, len(grid)):
        pred = a * grid[i - 1][1] + b * grid[i - 1][2]
        err += (grid[i][1] - pred) ** 2
        spread += (grid[i][1] - mean_w) ** 2
    nrmse = math.sqrt(err / max(spread, 1e-12))

    return dict(a=a, b=b, tau=tau, gain=gain, n=rows, nrmse=nrmse, t0=grid[0][0], t1=grid[-1][0])


def main(argv=None):
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("log")
    ap.add_argument("--start", type=float, help="window start, s from log start")
    ap.add_argument("--end", type=float, help="window end, s from log start")
    ap.add_argument(
        "--threshold",
        type=float,
        default=0.2,
        help="minimum input step to look for, rad/s (default 0.2)",
    )
    args = ap.parse_args(argv)

    if not os.path.exists(args.log):
        print(f"FAIL  no such log: {args.log}")
        return 1

    measured, command, source, err = load_roll_rate_and_input(args.log)
    if err:
        print(f"FAIL  {err}")
        return 1
    (t_g, w) = measured
    (t_u, u) = command
    print(f"input source: {source}")
    print(f"GYR2 samples: {len(t_g)}, input samples: {len(t_u)}")

    if args.start is not None and args.end is not None:
        t0, t1 = t_g[0] + args.start, t_g[0] + args.end
    else:
        i0, i1 = find_step(t_u, t_u and u, args.threshold)
        if i1 <= i0:
            print(
                "FAIL  no step of the requested size in the input -- "
                "fly a definite step, or lower --threshold"
            )
            return 1
        t0, t1 = t_u[i0], t_u[i1]
        print(f"auto window: {t0 - t_g[0]:.1f}s .. {t1 - t_g[0]:.1f}s ({t1 - t0:.2f}s)")

    r = fit(t_g, w, t_u and u, t0, t1)
    if r is None:
        print("FAIL  not enough usable samples in the window")
        return 2

    print()
    print(f"  a = {r['a']:.6f}   b = {r['b']:.6e}")
    print(f"  tau   = {r['tau'] * 1000:.1f} ms")
    print(f"  gain  = {r['gain']:.4f} (rad/s per rad/s of command)")
    print(f"  fit   = {r['n']} samples, NRMSE {100 * r['nrmse']:.1f} %")
    print()
    print(
        f"  Reference model in the firmware is Am = 166.6 rad/s, i.e. tau = {1000 / 166.6:.1f} ms."
    )
    print("  Compare that with the tau above: chapter 29 section 3 argues it is implausibly fast.")

    if r["nrmse"] > 0.35:
        print()
        print(
            "  INCONCLUSIVE: the residual is large. The usual cause is a "
            "closed-loop step, where the estimator's corrections sit between "
            "command and measurement (Appendix C, C.12). Fly the step with "
            "the rate loop in a pass-through mode, or treat this as a bound "
            "rather than an estimate."
        )
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
