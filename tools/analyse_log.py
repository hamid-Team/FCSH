#!/usr/bin/env python3
"""Summarise one armed window of an ArduCopter DataFlash log.

Usage:
  python3 tools/analyse_log.py <LOG.BIN> [--from 874.3] [--to 918.0]

If --from/--to are omitted, every armed window (EV Id=10 .. Id=11) is
auto-detected and each is summarised. Prints throttle, attitude, battery,
per-motor outputs and the motor-output imbalance, which is what actually
tells us whether the airframe can lift.
"""

import argparse
import math

from pymavlink import mavutil

TARGET = {"CTUN", "ATT", "BAT", "RCIN", "RCOU", "VIBE", "EV"}


def armed_windows(m):
    """Return a list of (t_arm, t_disarm) from EV Id 10 (armed) / 11 (disarmed)."""
    start = None
    windows = []
    while True:
        msg = m.recv_match()
        if msg is None:
            break
        if msg.get_type() != "EV":
            continue
        tid = getattr(msg, "Id", -1)
        t = msg.TimeUS / 1e6
        if tid == 10:
            start = t
        elif tid == 11 and start is not None:
            windows.append((start, t))
            start = None
    return windows


def summarise(path, t0, t1):
    m = mavutil.mavlink_connection(path, robust_parsing=True)
    samples = []
    cur = {}
    while True:
        msg = m.recv_match()
        if msg is None:
            break
        tt = msg.get_type()
        if tt not in TARGET:
            continue
        t = msg.TimeUS / 1e6
        if t < t0 or t > t1:
            continue
        if tt == "CTUN":
            cur["tho"] = msg.ThO
            cur["alt"] = msg.Alt
            cur["t"] = t
        elif tt == "ATT":
            # ATT.Roll/Pitch are stored in DEGREES in this firmware (log check:
            # a level aircraft logs ~1.1 deg, not ~0.02 rad). Do not convert.
            cur["roll"] = msg.Roll
            cur["pitch"] = msg.Pitch
        elif tt == "BAT":
            cur["v"] = msg.Volt
            cur["a"] = msg.Curr
        elif tt == "RCIN":
            cur["rc3"] = msg.C3
        elif tt == "RCOU":
            cur["m"] = (msg.C1, msg.C2, msg.C3, msg.C4)
        if all(k in cur for k in ("t", "roll", "v", "m")):
            samples.append(dict(cur))
            cur = {}
    if not samples:
        print("  (no samples in window)")
        return
    tho = [s["tho"] for s in samples]
    alt = [s["alt"] for s in samples]
    v = [s["v"] for s in samples]
    a = [s.get("a", 0) for s in samples]
    rc3 = [s.get("rc3", 0) for s in samples if "rc3" in s]
    roll = [s["roll"] for s in samples]
    pitch = [s["pitch"] for s in samples]
    motors = list(zip(*[s["m"] for s in samples]))
    print("  duration      %.1f s" % (t1 - t0))
    print(
        "  throttle ThO  %.0f%% .. %.0f%%   RC3 %d..%d"
        % (min(tho) * 100, max(tho) * 100, min(rc3) if rc3 else 0, max(rc3) if rc3 else 0)
    )
    print("  altitude      %.2f .. %.2f m  (span %.2f)" % (min(alt), max(alt), max(alt) - min(alt)))
    print(
        "  roll / pitch  %+.1f..%+.1f / %+.1f..%+.1f deg"
        % (min(roll), max(roll), min(pitch), max(pitch))
    )
    print(
        "  battery       %.2f .. %.2f V  (%.2f V/cell min)  current %.1f..%.1f A"
        % (min(v), max(v), min(v) / 3, min(a), max(a))
    )
    names = ["M1 FR", "M2 RR", "M3 RL", "M4 FL"]
    peaks = [max(c) for c in motors]
    for n, c in zip(names, motors):
        print("  %-6s out   %d .. %d" % (n, min(c), max(c)))
    spread = max(peaks) - min(peaks)
    print(
        "  MOTOR IMBALANCE at peak: %d us  (%s)" % (spread, "significant" if spread > 200 else "ok")
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("log")
    ap.add_argument("--from", dest="t0", type=float, default=None)
    ap.add_argument("--to", dest="t1", type=float, default=None)
    args = ap.parse_args()

    if args.t0 is not None and args.t1 is not None:
        print("window %.1f..%.1f s" % (args.t0, args.t1))
        summarise(args.log, args.t0, args.t1)
        return

    m = mavutil.mavlink_connection(args.log, robust_parsing=True)
    wins = armed_windows(m)
    print("armed windows: %s" % ["%.1f-%.1f" % w for w in wins])
    for t0, t1 in wins:
        print("\nwindow %.1f..%.1f s" % (t0, t1))
        summarise(args.log, t0, t1)


if __name__ == "__main__":
    main()
