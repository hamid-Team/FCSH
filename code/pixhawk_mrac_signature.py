#!/usr/bin/env python3
"""Check that the connected Pixhawk is running the MRAC shadow controller.

`UserCodeShadow.cpp` computes the MRAC rate law at 400 Hz on the Pixhawk and
reports it, without writing to any actuator. The panel already emits `A:R=`,
so that marker proves the userhooks are compiled in -- it does not prove the
shadow step is running. This looks for the lines only the shadow step emits:

    MRAC:u=      u, e, theta_x, theta_r at 1 Hz -- the law's own output
    MRAC:cmd=    the inputs that produced it, and the step count

The step count is the decisive marker. A build without the shadow step emits
the MRAC: prefix nowhere, and a step count that does not advance means the
fast loop is not calling it -- two different faults that a bare "MRAC: seen"
would conflate.

Shadow mode means u is computed and discarded. This script checks nothing
about actuators and makes no claim that the aircraft flies this law.

    ./pixhawk_mrac_signature.py                 # 40 s
    ./pixhawk_mrac_signature.py --seconds 20

Exit codes: 0 running and advancing, 1 no heartbeat, 2 not detected.
"""

import argparse
import json
import re
import sys
import time

try:
    from pymavlink import mavutil
except ImportError:  # pragma: no cover - only without pymavlink
    mavutil = None

LAW = "MRAC:u="
IO = "MRAC:cmd="
STEP_RE = re.compile(r"\bn=(\d+)")


def _open(port, baud=115200):
    return mavutil.mavlink_connection(port, baud=baud)


def _wait_vehicle(master, timeout=15):
    """Wait for a QUADROTOR heartbeat (type 2), not merely sysid 1.

    The Pico forwards its own ONBOARD_CONTROLLER heartbeat as sysid 1, so the
    first heartbeat on the wire is not reliably the vehicle.
    """
    end = time.time() + timeout
    while time.time() < end:
        hb = master.recv_match(type="HEARTBEAT", blocking=True, timeout=2)
        if hb is None:
            continue
        if hb.type == 2:
            return hb
    return None


def capture(master, seconds):
    """Collect STATUSTEXT lines for a while.

    Drain *everything* and filter: asking recv_match for type="STATUSTEXT"
    returned nothing on this link even while the board was emitting 55 texts
    in 6 s, because the text arrives packed with other messages in one read.
    """
    lines = []
    end = time.time() + seconds
    while time.time() < end:
        msg = master.recv_match(blocking=False)
        if msg is None:
            time.sleep(0.005)
            continue
        if msg.get_type() == "STATUSTEXT":
            lines.append(msg.text.strip())
    return lines


def analyse(lines):
    """Pure: decide from the lines whether the shadow step is running."""
    law = [l for l in lines if l.startswith(LAW)]
    io = [l for l in lines if l.startswith(IO)]
    steps = []
    for l in io:
        m = STEP_RE.search(l)
        if m:
            steps.append(int(m.group(1)))
    advancing = len(steps) >= 2 and steps[-1] > steps[0]
    return {
        "law_lines": len(law),
        "io_lines": len(io),
        "step_first": steps[0] if steps else None,
        "step_last": steps[-1] if steps else None,
        "advancing": advancing,
        "sample": law[0] if law else None,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--device", default=None,
                    help="serial port (default: resolved by USB identity)")
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--seconds", type=float, default=40.0)
    ap.add_argument("--json", dest="json_path", default=None)
    args = ap.parse_args(argv)
    # Resolve the autopilot by USB identity: /dev/ttyACM0 is not stable on
    # this bench, where the Pico and the Pixhawk both enumerate as ACM devices
    # (code/pixhawk_port.py explains the observed failure).
    if args.device is None:
        try:
            from pixhawk_port import autopilot_port
            args.device = autopilot_port()
        except ImportError:
            args.device = "/dev/ttyACM0"
        if args.device is None:
            sys.exit("no autopilot port: /dev/serial/by-id has no ArduPilot "
                     "entry and /dev/ttyACM* is ambiguous -- pass --device")

    if mavutil is None:
        sys.exit("pymavlink missing: pip3 install pymavlink")

    master = _open(args.device, args.baud)
    if _wait_vehicle(master) is None:
        print("FAIL no vehicle heartbeat (MAV_TYPE 2)")
        return 1

    lines = capture(master, args.seconds)
    master.close()
    res = analyse(lines)

    if args.json_path:
        with open(args.json_path, "w") as fh:
            json.dump(res, fh, indent=2)

    if res["law_lines"] == 0:
        print(
            f"absent: no {LAW} in {args.seconds:.0f} s "
            f"({len(lines)} status lines) -- the shadow step is not in this build"
        )
        return 2

    if not res["advancing"]:
        print(
            f"present but stalled: {res['law_lines']} law lines, step count "
            f"{res['step_first']}..{res['step_last']} -- the fast loop is not "
            "calling the shadow step"
        )
        return 2

    print(
        f"running: {LAW} seen {res['law_lines']}x, steps "
        f"{res['step_first']} -> {res['step_last']} -- the MRAC shadow "
        "controller is executing on the Pixhawk"
    )
    print(f"  {res['sample']}")
    print("  (shadow mode: u is computed and reported, no actuator is written)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
