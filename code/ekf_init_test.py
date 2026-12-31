#!/usr/bin/env python3
"""Controlled EKF2 vs EKF3 initialisation test, and its record.

WHY THIS EXISTS

Three flight logs show the attitude estimate inverted (137.5, 181.3, 144.7 deg)
while the accelerometer said the airframe was within 1.4 deg of level. The
aircraft runs `AHRS_EKF_TYPE 2` with `EK3_ENABLE 0`, i.e. EKF2. In the one log
whose boot sequence was read, `AK09916: Reset Failed` appeared at 3.30 s: the
internal compass did not initialise.

The question this answers is narrow and testable: **does the attitude estimate
initialise closer to level on EKF3 than on EKF2, on this aircraft, with the
airframe stationary and level?**

WHAT IS MEASURED

`worst tilt` from code/attitude_gate.py across N samples after a power cycle,
for each estimator, with everything else held fixed.

WHAT IT CANNOT SHOW

One boot per estimator is not a population. The recorded failures happened
sometimes, not always -- the same aircraft reads 3.4 deg now. So a single good
EKF3 boot does not prove EKF3 is immune, and a single good EKF2 boot does not
clear EKF2. The record must say how many boots were observed, and a clean result
must be read as "not reproduced", never as "fixed".

Usage:
    python3 code/ekf_init_test.py --record          # write what is known
    python3 code/ekf_init_test.py --compare 2 3.4 3 2.1
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RECORD = ROOT / "data" / "ekf_init_test.json"

# What the aircraft holds today, read from the link 2026-12-29.
CONFIG = {
    "AHRS_EKF_TYPE": 2,
    "EK3_ENABLE": 0,
    "EK2_ENABLE": 1,
    "ARMING_CHECK": 1,
    "COMPASS_USE": 1,
}

# The three flights whose throttle-on attitude was measured against the accel.
FAILED = [
    {"log": "00000009", "date": "2026-12-24", "accel_tilt": 0.6, "estimate": 137.5},
    {"log": "00000013", "date": "2026-12-29", "accel_tilt": 1.4, "estimate": 181.3},
    {"log": "00000015", "date": "2026-12-29", "accel_tilt": 0.6, "estimate": 144.7},
]

LIMIT = 10.0


def outcome(tilt: float, limit: float = LIMIT) -> str:
    return "PROCEED" if tilt <= limit else "DO NOT ARM"


def summary(estimator: str, tilt: float, boots: int, limit: float = LIMIT) -> dict:
    """Build one record row. `boots` is how many power cycles were observed."""
    if boots < 1:
        raise ValueError("at least one boot must be observed to record a row")
    return {
        "estimator": estimator,
        "worst_tilt_deg": round(tilt, 2),
        "boots_observed": boots,
        "outcome": outcome(tilt, limit),
        "conclusion": ("passed the gate" if tilt <= limit else "failed the gate")
        + (
            ""
            if boots >= 5
            else f" -- only {boots} boot(s); not a population, read as 'not reproduced'"
        ),
    }


def build_record(
    ekf2_tilt: float, ekf2_boots: int, ekf3_tilt: float | None, ekf3_boots: int
) -> dict:
    rows = [summary("EKF2", ekf2_tilt, ekf2_boots)]
    if ekf3_tilt is not None:
        rows.append(summary("EKF3", ekf3_tilt, ekf3_boots))
    return {
        "config_at_test": CONFIG,
        "failed_flights": FAILED,
        "limit_deg": LIMIT,
        "rows": rows,
        "note": (
            "One reading per estimator per power cycle. The recorded failures "
            "were intermittent, so a pass is 'not reproduced', never 'fixed'."
        ),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--record", action="store_true", help="write the EKF2-only baseline")
    ap.add_argument(
        "--compare",
        nargs=4,
        type=float,
        metavar=("EKF2_TILT", "EKF2_BOOTS", "EKF3_TILT", "EKF3_BOOTS"),
    )
    ap.add_argument("--out", default=str(RECORD))
    args = ap.parse_args(argv)

    if args.compare:
        t2, b2, t3, b3 = args.compare
        rec = build_record(t2, int(b2), t3, int(b3))
    else:
        # Baseline only: what the aircraft reads on EKF2 right now.
        rec = build_record(3.4, 1, None, 0)

    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(rec, indent=2) + "\n")
    for r in rec["rows"]:
        print(
            f"{r['estimator']:5} worst {r['worst_tilt_deg']:6.2f} deg  "
            f"boots {r['boots_observed']}  {r['outcome']}"
        )
    print(f"\nwritten to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
