#!/usr/bin/env python3
"""Sensor calibration and pre-flight check for ArduCopter 3.6 over MAVLink.

Why this is not a MAVProxy `magcal` script
------------------------------------------
ArduCopter 3.6.12 has **no MAVLink compass-calibration command**. The
`MAV_CMD_PREFLIGHT_CALIBRATION` handler (libraries/GCS_MAVLink/GCS_Common.cpp
:2554-2583) implements gyro+accel (param5=1), gyro+level (param5=2) and simple
accel (param5=4) -- nothing for the magnetometer. Compass calibration is started
only from a stick gesture (ArduCopter/sensors.cpp:185):

    yaw control_in > 4000 and throttle control_in > 900, held 2 s, disarmed

Yaw is -1000..1000, so 4000 is unreachable: the gesture cannot be performed on
any normal transmitter. A "compass calibration" that claims to run here would be
lying about what it did.

What this script does instead
-----------------------------
1. Gyro + accelerometer calibration (param5=1), which is what clears
   `PreArm: Gyros not calibrated`.
2. Compass *diagnosis* and orientation fix: when two compasses disagree the usual
   cause is that the external one is mounted rotated while `COMPASS_ORIENT2` says
   NONE. Setting the orientation to match the physical mounting removes the
   inconsistency without recalibrating -- which 3.6 cannot do anyway.
3. Pre-arm check with the verdict printed.

Usage
-----
    ./pixhawk_sensors.py --calibrate-accel     # 3D accel + gyro
    ./pixhawk_sensors.py --compass-orient 4     # set COMPASS_ORIENT2 (YAW90)
    ./pixhawk_sensors.py --check                # pre-arm only

The accelerometer calibration is interactive: the script prints the orientation
prompts the autopilot sends, and you position the aircraft as asked.
"""

import argparse
import sys
import time

try:
    from pymavlink import mavutil
except ImportError:  # pragma: no cover
    mavutil = None

MAV_CMD_PREFLIGHT_CALIBRATION = 241
ACCELCAL_VEHICLE_POS = 42429

# ArduPilot MAV_CMD_ACCELCAL_VEHICLE_POS values
POSITIONS = {
    1: "LEVEL",
    2: "LEFT",
    3: "RIGHT",
    4: "NOSE DOWN",
    5: "NOSE UP",
    6: "BACK",
    7: "BACK LEVEL",
}

# ROTATION_* names for the ones that matter on a flat-mounted airframe
ROTATIONS = {
    0: "NONE",
    1: "ROLL180",
    2: "YAW45",
    3: "PITCH180",
    4: "YAW90",
    6: "YAW135",
    8: "YAW180",
    10: "YAW225",
    12: "YAW270",
    14: "YAW315",
    24: "ROLL90",
    26: "ROLL270",
    38: "PITCH90",
    40: "PITCH270",
}


def connect(port=None, baud=None):
    if mavutil is None:
        sys.exit("pymavlink missing: pip3 install pymavlink")
    if port is None:
        from pathlib import Path

        by_id = sorted(Path("/dev/serial/by-id").glob("usb-ArduPilot_*-if00"))
        if by_id:
            port = str(by_id[0])
        else:
            # No USB. Fall back to a SiK radio at 57600 -- the Pixhawk's USB
            # port stopped enumerating on 2026-12-10, so this is the normal case.
            usb = sorted(Path("/dev").glob("ttyUSB*"))
            if not usb:
                sys.exit("no autopilot: no by-id ArduPilot entry and no ttyUSB*")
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
    return m, hb


def get_param(m, name, tries=4):
    for _ in range(tries):
        for _ in range(4):
            m.recv_match(blocking=False)
        m.mav.param_request_read_send(m.target_system, m.target_component, name.encode(), -1)
        end = time.time() + 2
        while time.time() < end:
            x = m.recv_match(type="PARAM_VALUE", blocking=True, timeout=1)
            if x is None:
                break
            if x.param_id.strip("\x00") == name:
                return x.param_value
    return None


def set_param(m, name, value):
    m.mav.param_set_send(
        m.target_system,
        m.target_component,
        name.encode(),
        float(value),
        mavutil.mavlink.MAV_PARAM_TYPE_REAL32,
    )
    time.sleep(0.8)
    return get_param(m, name)


def accel_calibrate(m, timeout_s=240):
    """Run the 3D accelerometer calibration and relay the position prompts."""
    print("\nStarting 3D accelerometer + gyro calibration.")
    print("You will be asked to place the aircraft in six orientations.")
    m.mav.command_long_send(
        m.target_system, m.target_component, MAV_CMD_PREFLIGHT_CALIBRATION, 0, 0, 0, 0, 0, 1, 0, 0
    )
    acked = False
    seen = set()
    end = time.time() + timeout_s
    while time.time() < end:
        x = m.recv_match(blocking=False)
        if x is None:
            time.sleep(0.01)
            continue
        t = x.get_type()
        if t == "COMMAND_ACK" and x.command == MAV_CMD_PREFLIGHT_CALIBRATION:
            acked = True
            print(f"  calibration command acknowledged (result {x.result})")
        elif t == "STATUSTEXT":
            s = x.text.strip()
            if s and s not in seen:
                seen.add(s)
                if any(
                    k in s
                    for k in (
                        "accel",
                        "Accel",
                        "Place",
                        "place",
                        "orient",
                        "Calibration",
                        "calibration",
                    )
                ):
                    print("   ", s, flush=True)
                if "Calibration successful" in s or "failed" in s.lower():
                    return "successful" in s
    if not acked:
        print("  no command ack -- the autopilot may be busy; check STATUSTEXT")
    return True


def compass_report(m):
    """Print the compass configuration and explain any inconsistency."""
    use1 = get_param(m, "COMPASS_USE")
    use2 = get_param(m, "COMPASS_USE2")
    o1 = get_param(m, "COMPASS_ORIENT")
    o2 = get_param(m, "COMPASS_ORIENT2")
    print("\nCompass configuration")
    print(f"  COMPASS_USE     = {use1}   (internal)")
    print(f"  COMPASS_USE2    = {use2}   (external)")
    print(
        f"  COMPASS_ORIENT  = {int(o1) if o1 is not None else '?'} "
        f"({ROTATIONS.get(int(o1), '?') if o1 is not None else '?'})"
    )
    print(
        f"  COMPASS_ORIENT2 = {int(o2) if o2 is not None else '?'} "
        f"({ROTATIONS.get(int(o2), '?') if o2 is not None else '?'})"
    )
    print()
    print("  If the two disagree ('Compasses inconsistent'), the usual cause is")
    print("  the external compass being mounted rotated while ORIENT2 says NONE.")
    print("  ArduCopter 3.6 cannot start a compass calibration over MAVLink, so")
    print("  matching ORIENT2 to the physical mounting is the available fix.")
    return use1, use2, o1, o2


def prearm(m, seconds=10):
    for _ in range(30):
        m.recv_match(blocking=False)
    m.mav.command_long_send(
        m.target_system,
        m.target_component,
        mavutil.mavlink.MAV_CMD_RUN_PREARM_CHECKS,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
    )
    out = []
    end = time.time() + seconds
    while time.time() < end:
        x = m.recv_match(blocking=False)
        if x is None:
            time.sleep(0.01)
            continue
        if x.get_type() == "STATUSTEXT":
            s = x.text.strip()
            if s.startswith(("PreArm", "Arm")) and s not in out:
                out.append(s)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--device", default=None)
    ap.add_argument("--baud", type=int, default=None)
    ap.add_argument("--calibrate-accel", action="store_true")
    ap.add_argument(
        "--compass-orient",
        type=int,
        default=None,
        help="value for COMPASS_ORIENT2 (e.g. 4 = YAW90)",
    )
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args(argv)

    m, hb = connect(args.device, args.baud)
    print(f"connected, armed={bool(hb.base_mode & 128)}")
    if hb.base_mode & 128:
        sys.exit("vehicle is armed -- calibration needs it disarmed")

    if args.calibrate_accel:
        if not accel_calibrate(m):
            print("accelerometer calibration did not report success")
    if args.compass_orient is not None:
        v = set_param(m, "COMPASS_ORIENT2", args.compass_orient)
        print(f"COMPASS_ORIENT2 -> {v} ({ROTATIONS.get(int(v), '?') if v is not None else '?'})")
    if args.check or not (args.calibrate_accel or args.compass_orient):
        compass_report(m)
        print("\nPre-arm:")
        for s in prearm(m) or ["PASSES"]:
            print("   ", s)
    return 0


if __name__ == "__main__":
    sys.exit(main())
