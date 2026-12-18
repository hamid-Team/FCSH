#!/usr/bin/env python3
"""Set and verify the aircraft's serial-port map, from the laptop over the
current link.

The intended map (confirmed 2026-12-18):

    SERIAL1  TELEM 1     TF-Luna lidar     2 (MAVLink? no: 9 rangefinder) @ 115
    SERIAL2  TELEM 2     SiK 100 mW radio  2 (MAVLink2)                    @ 57
    SERIAL3  GPS         GPS               5 (GPS)? -- NOT SET HERE, already working
    SERIAL4  SERIAL 4/5  Pico 2W           2 (MAVLink2)                    @ 115
    SERIAL5  SERIAL 4/5  Pi Zero 2W        2 (MAVLink2)                    @ 921
    SERIAL6  SERIAL 6    spare             -1 (disabled)

SERIAL3 is deliberately not in the default set: the GPS works and a wrong GPS
protocol value would break it, so the telrese  is left alone.

Every write is followed by a fresh read-back. A parameter that does not read
back at its intended value is reported as FAIL; the script exits non-zero.
`PARAM_SET` is sent as INT32 because this firmware silently ignores REAL32
writes (thesis Ch. 17).

Order of operations (the SiK radio is on the laptop's USB today; its other end
is not on the Pixhawk at all):

  1. Run this script with --apply over the radio link. It sets SERIAL2 (the
     port the Pi occupies today) to 57 baud for the SiK. The radio is not on
     that port yet, so nothing loses its link while the values are written.
  2. Unplug the Pi from TELEM 2 and plug the SiK into TELEM 2.
  3. Plug the Pi into the SERIAL 4/5 connector (SERIAL5 is already set @ 921).
  4. Reconnect the laptop to the aircraft through the SiK (its own USB radio)
     and run this script again without --apply: it must print ALL AS INTENDED.
  5. Run code/verify_serial2_pi.py on the Pi: that is the link proof.

Usage (from the repo, on the laptop, with the SiK attached):
    .venv/bin/python code/serial_port_map.py                # dry run: read only
    .venv/bin/python code/serial_port_map.py --apply        # write + read back
    .venv/bin/python code/serial_port_map.py --port /dev/ttyUSB0 --baud 57600

Exit codes: 0 everything as intended, 1 at least one parameter wrong,
2 no heartbeat (nothing could be verified).
"""

import argparse
import sys
import time

try:
    from pymavlink import mavutil
except ImportError:  # pragma: no cover
    mavutil = None

# (param, intended value, what it means)
INTENDED = [
    ("SERIAL2_PROTOCOL", 2, "TELEM 2: MAVLink2 (SiK radio)"),
    ("SERIAL2_BAUD", 57, "TELEM 2: 57600 baud (SiK radio)"),
    ("SERIAL3_PROTOCOL", 5, "GPS 1: GPS driver (read only in this script)"),
    ("SERIAL4_PROTOCOL", 2, "SERIAL 4/5: MAVLink2 (Pico)"),
    ("SERIAL4_BAUD", 115, "SERIAL 4/5: 115200 baud (Pico)"),
    ("SERIAL5_PROTOCOL", 2, "SERIAL 4/5: MAVLink2 (Pi Zero 2W)"),
    ("SERIAL5_BAUD", 921, "SERIAL 4/5: 921600 baud (Pi Zero 2W)"),
]

# Written on --apply. SERIAL3 is read-only here: the GPS works.
WRITE_SET = {
    "SERIAL2_PROTOCOL",
    "SERIAL2_BAUD",
    "SERIAL4_PROTOCOL",
    "SERIAL4_BAUD",
    "SERIAL5_PROTOCOL",
    "SERIAL5_BAUD",
}

# ArduPilot MAV_PARAM_TYPE_INT32 = 6
PARAM_TYPE_INT32 = 6


def read_param(mav, name, timeout=8.0, tries=3):
    """Ask for one parameter and return its value only if the FC echoes it.

    This must never return a DIFFERENT parameter's value. The first version
    accepted any PARAM_VALUE and compared names, so a reply for another
    parameter consumed the read. The second version's check happened to pass
    whenever the wanted reply arrived within the deadline, which is why a test
    written around arrival order passed against both. The property that
    actually matters is: no reply for this name, no number. Verified by
    test_read_param_*, which fail against the first version.

    The deadline bounds the wait; a name that never arrives is `none`, which
    the caller reports as FAIL rather than as a value.
    """
    for _ in range(tries):
        mav.mav.param_request_read_send(mav.target_system, mav.target_component, name.encode(), -1)
        end = time.time() + timeout / tries
        while time.time() < end:
            msg = mav.recv_match(type="PARAM_VALUE", blocking=True, timeout=0.5)
            if msg is None:
                continue
            pid = msg.param_id
            if isinstance(pid, (bytes, bytearray)):
                pid = pid.decode()
            if pid.rstrip("\x00") == name:
                return float(msg.param_value)
    return None


def same(actual, intended):
    if actual is None:
        return False
    return abs(actual - float(intended)) < 0.01


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="/dev/ttyUSB0")
    ap.add_argument("--baud", type=int, default=57600)
    ap.add_argument(
        "--apply", action="store_true", help="write the WRITE_SET values (default: read only)"
    )
    a = ap.parse_args()

    if mavutil is None:
        sys.exit("pymavlink missing")

    mav = mavutil.mavlink_connection(
        a.port, baud=a.baud, dialect="ardupilotmega", source_system=252
    )
    print(f"link: {a.port} @ {a.baud}")
    hb = mav.wait_heartbeat(timeout=15)
    if hb is None:
        print("FAIL: no heartbeat. The port map cannot be verified; nothing was read or written.")
        return 2
    sysid, compid = hb.get_srcSystem(), hb.get_srcComponent()
    mav.target_system, mav.target_component = sysid, compid
    print(f"heartbeat from sysid {sysid} compid {compid}")

    changes = []
    if a.apply:
        for name, value, _ in INTENDED:
            if name not in WRITE_SET:
                continue
            print(f"write {name} = {value} (INT32)")
            mav.mav.param_set_send(
                sysid, compid, name.encode(), int(round(value)), PARAM_TYPE_INT32
            )
            time.sleep(0.2)
            changes.append(name)

    print()
    print(f"{'parameter':22s} {'intended':>9s} {'actual':>9s}  verdict  (meaning)")
    fails = 0
    for name, value, meaning in INTENDED:
        actual = read_param(mav, name)
        ok = same(actual, value)
        if not ok:
            fails += 1
        shown = "none" if actual is None else f"{actual:g}"
        print(f"{name:22s} {value:>9} {shown:>9}  {'OK' if ok else 'FAIL':6s}  {meaning}")

    how = "after writing" if a.apply else "read only (pass --apply to write)"
    if a.apply:
        mav.close()
    print()
    print(f"summary: {fails} of {len(INTENDED)} parameters differ ({how})")
    if fails:
        print("FAIL: the aircraft does not yet carry the intended port map.")
        return 1
    print("ALL AS INTENDED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
