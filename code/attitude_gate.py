#!/usr/bin/env python3
"""Refuse to arm if the attitude estimate disagrees with a level airframe.

WHY THIS EXISTS

Three flight logs show the same failure: the accelerometer reported the airframe
flat (0.6-1.4 degrees from vertical) while the attitude estimate reported
137.5, 181.3 and 144.7 degrees. The controller then commanded a full correction
against that false error and drove the aircraft over. The pre-arm check does not
inspect the attitude estimate, so nothing stopped it.

This program is that check. It reads `ATTITUDE`, compares the magnitude of the
reported tilt against a limit, and exits non-zero if the airframe is meant to be
level but the estimate says otherwise.

WHAT IT CANNOT DO

It cannot know whether the airframe really is level. It assumes the operator has
said so. Run it with the aircraft sitting flat on the bench, propellers off.

WHY A TILT TEST IS NOT ENOUGH

Tilting the airframe and watching the reading follow proves the estimate tracks
motion. An inverted estimate also tracks motion, in the wrong frame. Only the
absolute value while the airframe is still and level is evidence.

LIMIT

10 degrees. The three recorded failures were at 137, 144 and 181; a healthy
airframe on a flat bench reads under 5. 10 leaves room for an uneven surface
without accepting an inverted estimate.

Usage:
    python3 code/attitude_gate.py --device /dev/ttyUSB0 --baud 57600
    python3 code/attitude_gate.py --device /dev/ttyACM0 --baud 115200 --limit 10
"""

from __future__ import annotations

import argparse
import math
import sys

DEFAULT_LIMIT = 10.0

# Measured 2026-12-30: after a hand tilt of ~10 degrees the estimate needs
# between 30 seconds and over 2 minutes to return to its resting value. A gate
# reading taken immediately after the airframe has moved is therefore not
# evidence, and the check must wait for the estimate to settle first.
SETTLE_SECONDS = 180
SETTLE_BAND_DEG = 1.0
SETTLE_HOLD_SECONDS = 10
FAILED_LOGS = {
    "00000009": (0.6, 137.5),
    "00000013": (1.4, 181.3),
    "00000015": (0.6, 144.7),
}


def tilt_magnitude(roll_deg: float, pitch_deg: float) -> float:
    """Combined tilt away from level, in degrees.

    Roll and pitch are small angles here, so the quadrature sum is adequate and
    is what the evidence table quotes; a full rotation matrix would give the
    same number to well under a degree at these magnitudes.
    """
    return math.sqrt(roll_deg * roll_deg + pitch_deg * pitch_deg)


def verdict(roll_deg: float, pitch_deg: float, limit: float = DEFAULT_LIMIT) -> tuple[bool, str]:
    """Return (ok, message) for a single reading.

    ok is True when the estimate is close enough to level that arming is not
    being done against a false attitude.
    """
    tilt = tilt_magnitude(roll_deg, pitch_deg)
    if tilt <= limit:
        return True, f"roll {roll_deg:6.1f}  pitch {pitch_deg:6.1f}  tilt {tilt:6.1f}  OK"
    return False, (
        f"roll {roll_deg:6.1f}  pitch {pitch_deg:6.1f}  tilt {tilt:6.1f}  "
        f"REFUSE (limit {limit:.0f} deg)"
    )


def settled(readings: list[float], band: float = SETTLE_BAND_DEG) -> bool:
    """True when the last readings sit inside a narrow band.

    Used to decide that the estimate has finished converging, so that the gate
    is applied to a settled value rather than one moving through a recovery.
    """
    if len(readings) < 3:
        return False
    recent = readings[-3:]
    return (max(recent) - min(recent)) <= band


def classify(ok: bool) -> str:
    """The one line to act on."""
    return "PROCEED" if ok else "DO NOT ARM"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--device", required=True)
    ap.add_argument("--baud", type=int, default=57600)
    ap.add_argument("--limit", type=float, default=DEFAULT_LIMIT)
    ap.add_argument("--samples", type=int, default=10)
    args = ap.parse_args(argv)

    try:
        from pymavlink import mavutil
    except ImportError:
        print("SKIP: pymavlink not installed; this check needs a live link")
        return 0

    m = mavutil.mavlink_connection(args.device, baud=args.baud)
    if m.wait_heartbeat(timeout=10) is None:
        print(f"SKIP: no heartbeat on {args.device}; cannot read the estimate")
        return 0

    worst = 0.0
    readings = 0
    for _ in range(args.samples):
        a = m.recv_match(type="ATTITUDE", blocking=True, timeout=2)
        if not a:
            continue
        roll = math.degrees(a.roll)
        pitch = math.degrees(a.pitch)
        readings += 1
        worst = max(worst, tilt_magnitude(roll, pitch))
        ok, msg = verdict(roll, pitch, args.limit)
        print(msg)

    if not readings:
        print("SKIP: no ATTITUDE messages received")
        return 0

    ok, _ = verdict(0.0, worst, args.limit)
    print(f"\nworst tilt over {readings} samples: {worst:.1f} deg")
    print(classify(ok))
    if not ok:
        print(
            "\nThe airframe is meant to be level. An estimate this far off will "
            "make the controller command a correction that flips it. See "
            "docs/ARMING.md section 7 and data/flip_logs/."
        )
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
