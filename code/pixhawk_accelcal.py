#!/usr/bin/env python3
"""3D accelerometer calibration for ArduCopter 3.6, driven the way Copter expects.

Why the previous attempt failed
-------------------------------
`MAV_CMD_ACCELCAL_VEHICLE_POS` (42429) is implemented in ArduPlane, Rover and
AntennaTracker -- **not in ArduCopter 3.6**. Sending it returns
MAV_RESULT_FAILED and does nothing.

Copter's routine (libraries/GCS_MAVLink/GCS_Common.cpp:2554) is a state machine
started by `MAV_CMD_PREFLIGHT_CALIBRATION` with param5=1. It then emits

    "Place vehicle <orientation> and press any key"

and **advances to the next orientation only when another param1=1 command
arrives**. The autopilot decides when the sample is good; the GCS sends "done,
next".

Over a 57600 baud SiK radio the prompt text arrives late, so this script does not
wait for it -- it sends the "next position" command on a timer *after* giving the
operator time to place the aircraft, which is what clicking "next" in a GCS does.

Status on this aircraft (2026-12-11): **it did not complete.** Running it, the
autopilot sent `Initialising APM` and restarted -- the board rebooted on
receiving the calibration command, so no orientation was ever sampled and
`INS_ACCOFFS_X/Y/Z` stayed 0. A Pixhawk that resets on a command is usually
power or watchdog, not software: the pack was at ~10.97 V at the time, 0.17 V
above its own `BATT_LOW_VOLT`. Re-run this only on a healthy, fully charged
pack. The script is kept because the *method* is right -- repeat the param5=1
command after each orientation, which is what a GCS "next" does -- and because
the wrong method (`ACCELCAL_VEHICLE_POS`) is easy to reach for and does nothing
on Copter.

Usage:
    ./pixhawk_accelcal.py                 # interactive, six positions
    ./pixhawk_accelcal.py --seconds 8     # longer settle time per position
"""

import argparse
import sys
import time

try:
    from pymavlink import mavutil
except ImportError:  # pragma: no cover
    mavutil = None

MAV_CMD_PREFLIGHT_CALIBRATION = 241

POSITIONS = [
    ("LEVEL", "flat and upright, as it sits in flight"),
    ("LEFT", "on its LEFT side (left props down)"),
    ("RIGHT", "on its RIGHT side (right props down)"),
    ("NOSE DOWN", "nose pointing straight DOWN"),
    ("NOSE UP", "nose pointing straight UP"),
    ("BACK", "upside down, belly up"),
]


def connect(port=None, baud=None):
    if mavutil is None:
        sys.exit("pymavlink missing")
    if port is None:
        from pathlib import Path

        by_id = sorted(Path("/dev/serial/by-id").glob("usb-ArduPilot_*-if00"))
        if by_id:
            port = str(by_id[0])
        else:
            usb = sorted(Path("/dev").glob("ttyUSB*"))
            if not usb:
                sys.exit("no autopilot found")
            port = str(usb[0])
    if baud is None:
        baud = 57600 if "ttyUSB" in port else 115200
    m = mavutil.mavlink_connection(port, baud=baud)
    hb = None
    end = time.time() + 30
    while time.time() < end:
        x = m.recv_match(type="HEARTBEAT", blocking=True, timeout=3)
        if x and x.type == 2:
            hb = x
            break
    if hb is None:
        sys.exit(f"no vehicle heartbeat on {port}")
    if hb.base_mode & 128:
        sys.exit("vehicle is armed -- disarm first")
    return m


def next_position(m, wait=4.0):
    """Send the 'advance to next orientation' command."""
    for _ in range(4):
        m.recv_match(blocking=False)
    m.mav.command_long_send(
        m.target_system, m.target_component, MAV_CMD_PREFLIGHT_CALIBRATION, 0, 0, 0, 0, 0, 1, 0, 0
    )
    end = time.time() + wait
    while time.time() < end:
        x = m.recv_match(blocking=False)
        if x is None:
            time.sleep(0.01)
            continue
        if x.get_type() == "STATUSTEXT":
            s = x.text.strip()
            if s:
                print(f"       {s}", flush=True)
                if "Calibration successful" in s:
                    return "SUCCESS"
                if "failed" in s.lower():
                    return "FAIL"


def get_param(m, name, tries=4):
    for _ in range(tries):
        for _ in range(4):
            m.recv_match(blocking=False)
        m.mav.param_request_read_send(m.target_system, m.target_component, name.encode(), -1)
        end = time.time() + 2
        while time.time() < end:
            x = m.recv_match(type="PARAM_VALUE", blocking=True, timeout=1)
            if x and x.param_id.strip("\x00") == name:
                return x.param_value
    return None


def main(argv=None):
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--device", default=None)
    ap.add_argument("--baud", type=int, default=None)
    ap.add_argument(
        "--seconds", type=float, default=7.0, help="settle time per orientation (default 7 s)"
    )
    ap.add_argument(
        "--dry-run", action="store_true", help="print the sequence and exit"
    )
    args = ap.parse_args(argv)

    m = connect(args.device, args.baud)
    print("connected, disarmed")

    if args.dry_run:
        print("\nSequence that would be run:")
        for i, (name, text) in enumerate(POSITIONS, 1):
            print(f"  {i}  {name:10s} {text}")
        return 0

    print("\nStarting 3D accel calibration.")
    m.mav.command_long_send(
        m.target_system, m.target_component, MAV_CMD_PREFLIGHT_CALIBRATION, 0, 0, 0, 0, 0, 1, 0, 0
    )
    time.sleep(3.0)

    for i, (name, text) in enumerate(POSITIONS):
        print(f"\n>>> {name}: place the aircraft {text}")
        print(f"    hold STILL for {args.seconds:.0f} s, then press Enter", flush=True)
        time.sleep(args.seconds)
        res = next_position(m)
        if res == "SUCCESS":
            print("\n  calibration reported SUCCESS")
            break
        if res == "FAIL":
            print("\n  calibration reported FAILED")
            break
    time.sleep(2.0)

    print("\nResult:")
    for k in ("INS_ACCOFFS_X", "INS_ACCOFFS_Y", "INS_ACCOFFS_Z", "INS_ACCSCAL_X"):
        print(f"  {k:16s} = {get_param(m, k)}")
    print("  (offsets all zero means it did not take)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
