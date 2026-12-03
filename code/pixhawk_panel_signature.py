#!/usr/bin/env python3
"""Identify which panel the connected Pixhawk is running, from its console.

The thesis (Chapter 29) asks whether the aircraft runs the tree in the
repository. Two files can produce the panel's messages:

    code/UserCodePanel.cpp        the read-only test panel
    ArduCopter/UserCode.cpp       the controller reference

They share eight of their ten message prefixes, so a glance at the console
cannot tell them apart. Two prefixes separate them exactly:

    CMP0: / CMP1:   only in UserCodePanel.cpp
    Mode:           only in ArduCopter/UserCode.cpp

This script captures STATUSTEXT for a fixed window, counts the prefixes, and
says which file the aircraft matches. It also records the AUTOPILOT_VERSION so
the result carries the firmware it was taken from.

    ./pixhawk_panel_signature.py                    # 40 s, writes JSON
    ./pixhawk_panel_signature.py --seconds 20
    ./pixhawk_panel_signature.py --device /dev/ttyACM0 --out sig.json

Requires pymavlink and a powered Pixhawk on USB.

Exit codes: 0 identified, 1 no heartbeat, 2 inconclusive.
"""

import argparse
import json
import os
import sys
import time

try:
    from pymavlink import mavutil
except ImportError:
    sys.exit("pymavlink missing:  pip3 install pymavlink")

PANEL_ONLY = ("CMP0:", "CMP1:")
CTRL_ONLY = ("Mode:",)


def capture(device, baud, seconds, out_path):
    master = mavutil.mavlink_connection(device, baud=baud)
    if master.wait_heartbeat(timeout=15) is None:
        print(f"FAIL  no heartbeat from {device}")
        return None

    master.mav.command_long_send(
        master.target_system,
        master.target_component,
        mavutil.mavlink.MAV_CMD_REQUEST_AUTOPILOT_CAPABILITIES,
        0,
        1,
        0,
        0,
        0,
        0,
        0,
        0,
    )

    counts, version = {}, None
    # Ask again until the reply arrives: one request can be dropped, especially
    # while the panel is emitting its 1 Hz burst.
    next_req = time.time() + 3
    end = time.time() + seconds
    while time.time() < end:
        if version is None and time.time() >= next_req:
            master.mav.command_long_send(
                master.target_system, master.target_component,
                mavutil.mavlink.MAV_CMD_REQUEST_AUTOPILOT_CAPABILITIES,
                0, 1, 0, 0, 0, 0, 0, 0)
            next_req = time.time() + 3
        msg = master.recv_match(blocking=False)
        if not msg:
            time.sleep(0.02)
            continue
        if msg.get_type() == "AUTOPILOT_VERSION":
            fw = msg.flight_sw_version
            version = f"{(fw >> 24) & 0xFF}.{(fw >> 16) & 0xFF}.{(fw >> 8) & 0xFF}"
        elif msg.get_type() == "STATUSTEXT":
            text = msg.text.strip()
            key = text.split(":")[0] + ":" if ":" in text else text[:8]
            counts[key] = counts.get(key, 0) + 1

    result = {
        "captured_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "device": device,
        "seconds": seconds,
        "autopilot_version": version,
        "prefix_counts": counts,
        "panel_markers": {k: counts.get(k, 0) for k in PANEL_ONLY},
        "controller_markers": {k: counts.get(k, 0) for k in CTRL_ONLY},
    }
    if out_path:
        os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
        with open(out_path, "w") as fh:
            json.dump(result, fh, indent=1)
    return result


def classify(result):
    panel = sum(result["panel_markers"].values())
    ctrl = sum(result["controller_markers"].values())
    if panel and not ctrl:
        return "code/UserCodePanel.cpp", "read-only test panel"
    if ctrl and not panel:
        return "ArduCopter/UserCode.cpp", "controller reference"
    if not panel and not ctrl:
        return None, "neither marker seen -- run longer, or the panel is not loaded"
    return None, "both markers seen -- inconsistent, investigate"


def main(argv=None):
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--device", default="/dev/ttyACM0")
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--seconds", type=float, default=40.0)
    ap.add_argument("--out", default="data/pixhawk/panel_signature.json")
    args = ap.parse_args(argv)

    result = capture(args.device, args.baud, args.seconds, args.out)
    if result is None:
        return 1

    print(f"firmware: ArduCopter {result['autopilot_version']}")
    print("prefixes:", ", ".join(f"{k}x{v}" for k, v in sorted(result["prefix_counts"].items())))
    print(f"panel markers     {result['panel_markers']}")
    print(f"controller markers {result['controller_markers']}")
    print()

    match, what = classify(result)
    if match:
        print(f"running: {match}  ({what})")
        if args.out:
            print(f"evidence: {args.out}")
        return 0
    print(f"inconclusive: {what}")
    return 2


if __name__ == "__main__":
    sys.exit(main())
