#!/usr/bin/env python3
"""Build the SITL launch file for replaying this aircraft's parameters.

WHY THIS EXISTS

A parameter file written for the aircraft does not contain only the aircraft's
settings. Mixed in with gains and thresholds are parameters that describe
*which sensor and which frame the firmware should talk to*:

  COMPASS_USE, COMPASS_USE2, COMPASS_USE3   -- which compass slot is the live one
  COMPASS_DEV_ID, COMPASS_DEV_ID2, ...      -- the identity of the compass in that slot
  SERVO1_FUNCTION ... SERVO4_FUNCTION       -- which physical output each motor drives
  FRAME_TYPE, FRAME_CLASS                   -- which mixer the output order assumes

On the aircraft those values are correct: they describe its wiring and its
magnetometer. In a simulator they are an assumption about someone else's
hardware, and the simulator is right about itself.

WHAT WENT WRONG WITHOUT THIS

Loading the aircraft projection into ArduCopter 4.6.3 SITL reproduced two
distinct failures, both caused by carrying a sensor/frame fact that was true on
the aircraft and false in the simulator:

  1. The aircraft's COMPASS_* block -- its device IDs, offsets and orientation
     -- describes one physical magnetometer. Carried into the simulator it
     leaves RAW_IMU reporting 0,0,0, and pre-arm refuses with
     "Check mag field: 0". (The slot number was investigated first and was a
     red herring: COMPASS_USE=1 into slot 0 works fine once the device IDs and
     offsets are gone.) The fix is to carry no COMPASS_* at all.

  2. SERVO1..4_FUNCTION = 33,36,34,35 assigns motors 1,4,2,3 to outputs 1..4.
     That is a real aircraft wiring order. The stock SITL X airframe has the
     standard 1,2,3,4 layout, so the mixer and the physics disagree; the
     vehicle holds a level attitude and sinks, with one motor commanded high
     and its diagonal partner at idle.

These are not gain errors and no gain fixes them. They are prerequisites, and
they must be visible in the launch file rather than typed by hand, because a
`param set` after boot is applied too late to fix a compass slot that already
produced a bad yaw.

WHAT THIS TOOL EMITS

A small .parm file, sorted, one NAME,VALUE per line, that the launch adds AFTER
the projection, so it wins. It contains only:
  * (nothing about the compass -- it is deliberately not touched),
  * the ground-contact model, because SIM_GND_BEHAV=-1 leaves the vehicle free
    to fall through the ground plane,
  * the frame and servo mapping restored to the simulator's own layout,
  * an optional hover-throttle override for a plant whose mass is not ours.

The projection itself is unchanged: this is an OVERLAY, so the aircraft's real
values stay authored in one place, and the fact that the simulator needed
different ones is written down where a reader will find it.

Usage:
    python3 tools/sitl_launch_param.py -o /tmp/sitl_launch.parm
    python3 tools/sitl_launch_param.py -o out.parm --keep-hover-throttle
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# No compass parameters at all -- deliberately empty, and it must stay empty.
#
# The earlier version of this file wrote COMPASS_USE/2/3 to select "a live
# slot". That was based on a wrong diagnosis and is now removed. Measured on
# 2026-12-29: with no COMPASS_* carried, SITL brings up MAG0 by itself
# (RAW_IMU xmag 224 ymag 80 zmag -528, magnitude ~580), solves yaw, and arms
# under full checks. With the aircraft's COMPASS_* block carried, RAW_IMU
# reports 0,0,0 and pre-arm refuses with "Check mag field: 0".
#
# The slot number was never the cause. COMPASS_DEV_ID and the offsets were: a
# device ID naming hardware SITL does not have stops the driver attaching to
# the sensor SITL does populate. So the rule is not "pick another slot", it is
# "carry none" -- see COMPASS and FORBIDDEN below.
COMPASS: dict[str, str] = {}

# Names that must never be written to the overlay. A device ID, an offset or a
# calibration value describes one physical sensor and is meaningless, or
# actively harmful, on another. Kept as data so the test and the gate can both
# assert it without repeating the list.
FORBIDDEN_PREFIXES = ("COMPASS_", "INS_", "CAL_")

# Ground contact. -1 is not a contact mode the terrestrial simulator honours;
# with it the vehicle can pass through the ground plane and "SIM Hit ground"
# repeats forever while the attitude stays level.
GROUND = {"SIM_GND_BEHAV": "1"}

# Frame. copter-X.parm sets FRAME_CLASS 1 / FRAME_TYPE 1 for the X mixer; the
# physics model is chosen with `-f X` (which passes --model X). Writing the two
# again here keeps the overlay self-describing when it is read on its own.
FRAME = {
    "FRAME_CLASS": "1",
    "FRAME_TYPE": "1",
}

# Standard X output order: output 1..4 -> motor 1..4. The aircraft's
# 33,36,34,35 is a wiring compensation, not a typo, and is deliberately not
# carried here. See the module docstring.
SERVO = {
    "SERVO1_FUNCTION": "33",
    "SERVO2_FUNCTION": "34",
    "SERVO3_FUNCTION": "35",
    "SERVO4_FUNCTION": "36",
}

# Optional. The aircraft hovers at 27% throttle (MOT_THST_HOVER 0.272); the SITL
# X plant has a different mass, so its hover point is elsewhere. Passing this
# changes the controller's starting estimate only; it does not make the plant
# the aircraft.
HOVER = {"MOT_THST_HOVER": "0.5"}

HEADER = """\
# SITL launch overlay -- generated by tools/sitl_launch_param.py
#
# Loaded AFTER params/sitl_4.6_from_aircraft.parm on the sim_vehicle.py command
# line so these values win. They describe the SIMULATOR's sensors and frame,
# not the aircraft's; the aircraft's own values stay in the projection.
#
# Do not merge these into the projection: the projection is attributed to the
# aircraft, and this overlay is not.
"""


def overlay_text(keep_hover_throttle: bool = False) -> str:
    """Return the overlay file body.

    `keep_hover_throttle` adds MOT_THST_HOVER=0.5. It is off by default because
    the projection already carries the aircraft's own 0.272 and silently
    replacing it would hide the plant difference the overlay exists to expose.
    """
    body: dict[str, str] = {}
    for group in (COMPASS, GROUND, FRAME, SERVO):
        body.update(group)
    if keep_hover_throttle:
        body.update(HOVER)
    lines = [HEADER]
    for name in sorted(body):
        lines.append(f"{name},{body[name]}\n")
    return "".join(lines)


def parse_parm(text: str) -> dict[str, str]:
    """Parse a NAME,VALUE .parm body into a dict, ignoring comments."""
    out: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if "," not in line:
            raise ValueError(f"not NAME,VALUE: {line!r}")
        name, value = line.split(",", 1)
        out[name.strip()] = value.strip()
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("-o", "--output", required=True, help="path to write")
    ap.add_argument(
        "--keep-hover-throttle",
        action="store_true",
        help="also write MOT_THST_HOVER 0.5 (plant mismatch probe)",
    )
    args = ap.parse_args(argv)
    text = overlay_text(args.keep_hover_throttle)
    # Parse what we are about to write: a malformed overlay is refused here
    # rather than discovered by a boot that silently ignores a line.
    parse_parm(text)
    Path(args.output).write_text(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
