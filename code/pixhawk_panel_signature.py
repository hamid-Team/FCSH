#!/usr/bin/env python3
"""Check that the connected Pixhawk is running this repository's UserCode.cpp.

Chapter 29 asked whether the aircraft runs the tree in the repository and, if
not, what it runs instead. The honest answer turned out to be neither of the
two things that question imagined: there is one UserCode.cpp, its output
rotates through three items on a slow loop, and the only question worth asking
of the console is whether *this build* is on the board.

That is what this script answers, by looking for a marker the current source
emits and an earlier build did not.

    A:R=        the 1 Hz attitude line, emitted only when the userhooks are
                compiled in (they sat behind #ifdefs whose defines were
                commented out in APM_Config.h, so older builds linked empty
                functions and produced none of this)
    Mode:       case 2 of the 0.2 Hz rotation, so it appears once per 15 s
    CMP%u:      case 1 of the same rotation; at runtime prints CMP0:, CMP1:
    Gp:         case 0 of the same rotation

The decisive marker is A:R=: it is the one line that cannot appear unless the
panel is actually executing.

    ./pixhawk_panel_signature.py                 # 40 s, writes JSON
    ./pixhawk_panel_signature.py --seconds 20

Exit codes: 0 panel detected and running, 1 no heartbeat, 2 not detected.
"""

import argparse
import json
import os
import sys
import time

try:
    from pymavlink import mavutil
except ImportError:  # pragma: no cover - only without pymavlink
    # Not sys.exit(): importing this module must not kill the caller, or its
    # pure functions cannot be tested. main() reports the absence.
    mavutil = None

# Emitted at 1 Hz only when the userhooks are compiled in.
DECISIVE = ("A:R=",)

# Emitted at 0.2 Hz, one item per 5 s, cycling through three cases. Their
# presence is corroborating, not decisive: a 30 s capture may see only two.
ROTATING = ("Gp:", "CMP0:", "Mode:")


def capture(device, baud, seconds, out_path):
    master = mavutil.mavlink_connection(device, baud=baud)
    if master.wait_heartbeat(timeout=15) is None:
        print(f"FAIL  no heartbeat from {device}")
        return None

    counts, version = {}, None
    next_req = time.time() + 3
    end = time.time() + seconds
    while time.time() < end:
        if version is None and time.time() >= next_req:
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
            for key in DECISIVE + ROTATING:
                if text.startswith(key):
                    counts[key] = counts.get(key, 0) + 1

    result = {
        "captured_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "device": device,
        "seconds": seconds,
        "autopilot_version": version,
        "counts": counts,
        "decisive": {k: counts.get(k, 0) for k in DECISIVE},
        "rotating": {k: counts.get(k, 0) for k in ROTATING},
    }
    if out_path:
        os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
        with open(out_path, "w") as fh:
            json.dump(result, fh, indent=1)
    return result


def classify(result):
    """Return (verdict, explanation).

    Verdict is 'running', 'silent' or 'absent'. The rotating items are
    reported but never decide the outcome: they cycle over 15 s, so a short
    capture legitimately sees only some of them, and reading absence as
    evidence is what produced a wrong answer once already.
    """
    decisive = sum(result["decisive"].values())
    rotating = sum(result["rotating"].values())

    if decisive:
        return "running", (
            f"A:R= seen {result['decisive']['A:R=']}x: the userhooks are "
            f"compiled in and the panel is executing "
            f"({rotating} rotating-detail line(s) also seen)"
        )
    if rotating:
        return "silent", (
            "rotating detail seen but no A:R=: userhooks compiled in, yet the "
            "1 Hz line is absent -- investigate the fast loop"
        )
    return "absent", (
        "neither the 1 Hz line nor the rotating detail: the panel is not in "
        "this firmware (check USERHOOK_* in APM_Config.h)"
    )


def main(argv=None):
    if mavutil is None:
        sys.exit("pymavlink missing:  pip3 install pymavlink")
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--device", default=None,
                    help="serial port (default: resolved by USB identity)")
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--seconds", type=float, default=40.0)
    ap.add_argument("--out", default="data/pixhawk/panel_signature.json")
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

    result = capture(args.device, args.baud, args.seconds, args.out)
    if result is None:
        return 1

    print(f"firmware: ArduCopter {result['autopilot_version']}")
    print("counts:", ", ".join(f"{k}x{v}" for k, v in sorted(result["counts"].items())))
    print()

    verdict, why = classify(result)
    print(f"{verdict}: {why}")
    if args.out:
        print(f"evidence: {args.out}")
    return 0 if verdict == "running" else 2


if __name__ == "__main__":
    sys.exit(main())
