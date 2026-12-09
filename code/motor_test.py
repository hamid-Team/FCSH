#!/usr/bin/env python3
"""Spin each motor in turn, at low throttle, with props off.

Step 3 of the bench sequence: prove that the four ESCs respond and that the
mixer's motor numbering matches the airframe. It needs no battery sensing --
a power module with a dead divider still passes power, so the ESCs spin even
when the autopilot reads 0 V. That is the point of testing this here rather
than after fixing the sensing fault.

SAFETY
  * props off, always
  * aircraft held down or clamped: a 2212 on 3S at 10 % will move a loose frame
  * one motor at a time, two seconds each

What it establishes
  * each motor spins (an ESC or wiring fault shows as silence)
  * which physical position each number drives (a swapped pair is a yaw on
    first flight, not a bench fault)

What it does not
  * the direction of rotation. That is visual: motor 1 clockwise, 2 clockwise,
    3 counter-clockwise, 4 counter-clockwise, seen from above. The script
    prints the expected sense so you can compare.

Usage:
    ./motor_test.py                 # all four, 10 %, 2 s each
    ./motor_test.py --motor 3       # one motor
    ./motor_test.py --percent 8 --seconds 1.5
"""

import argparse
import sys
import time

try:
    from pymavlink import mavutil
except ImportError:  # pragma: no cover
    mavutil = None

# Motor number, the physical position it should drive, and its sense.
EXPECTED = {
    1: ("front right", "clockwise"),
    2: ("rear right", "clockwise"),
    3: ("rear left", "counter-clockwise"),
    4: ("front left", "counter-clockwise"),
}

MAV_CMD_DO_MOTOR_TEST = 209


def preflight(master):
    """Refuse to spin anything unless the aircraft says it is safe to."""
    hb = master.recv_match(type="HEARTBEAT", blocking=True, timeout=5)
    if hb is None:
        return "no heartbeat"
    if hb.base_mode & 128:
        return (
            "the aircraft is ARMED -- disarm it first; this script does not "
            "test motors on an armed vehicle"
        )
    if hb.type != 2:
        return f"heartbeat is MAV_TYPE {hb.type}, not QUADROTOR (2)"

    rc = master.recv_match(type="RC_CHANNELS", blocking=True, timeout=5)
    if rc is None or rc.chancount == 0:
        return "no RC input -- spin commands need a live transmitter"
    return None


def spin(master, motor, percent, seconds):
    master.mav.command_long_send(
        master.target_system,
        master.target_component,
        MAV_CMD_DO_MOTOR_TEST,
        0,
        float(motor),  # param1: motor number
        0.0,  # param2: throttle type, 0 = percent
        float(percent),  # param3: percentage
        float(seconds),  # param4: timeout
        0.0,
        0.0,
        0.0,
    )  # param5-7


def main(argv=None):
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--device", default=None,
                    help="serial port (default: resolved by USB identity)")
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--motor", type=int, choices=[1, 2, 3, 4], default=None)
    ap.add_argument("--percent", type=float, default=10.0)
    ap.add_argument("--seconds", type=float, default=2.0)
    ap.add_argument("--yes", action="store_true", help="skip the interactive confirmation")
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
        sys.exit("pymavlink missing:  pip3 install pymavlink")

    master = mavutil.mavlink_connection(args.device, baud=args.baud)
    if master.wait_heartbeat(timeout=15) is None:
        sys.exit(f"FAIL  no heartbeat from {args.device}")

    master.mav.request_data_stream_send(master.target_system, master.target_component, 6, 10, 1)

    reason = preflight(master)
    if reason:
        sys.exit(f"FAIL  {reason}")

    motors = [args.motor] if args.motor else [1, 2, 3, 4]

    print("Motor test: props OFF, aircraft held down.")
    for n in motors:
        pos, sense = EXPECTED[n]
        print(f"  motor {n}: {pos}, should turn {sense}")
    print(f"  {args.percent:.0f} % for {args.seconds:.1f} s each")
    if not args.yes:
        input("Press Enter to spin, or Ctrl-C to abort... ")

    for n in motors:
        pos, sense = EXPECTED[n]
        print(f"\n  spinning motor {n} ({pos}) ...", end="", flush=True)
        spin(master, n, args.percent, args.seconds)
        # Watch for its own acknowledgement and any refusal
        end = time.time() + args.seconds + 1.5
        refused = None
        while time.time() < end:
            msg = master.recv_match(type="STATUSTEXT", blocking=False)
            if msg and any(k in msg.text for k in ("Motor", "motor test", "denied")):
                refused = msg.text.strip()
            time.sleep(0.02)
        if refused:
            print(f" refused: {refused}")
        else:
            print(f" commanded. Did it turn {sense}, at {pos}? (y/n) ", end="")
            # Answering is optional when --yes was passed; record what was seen.
            if not args.yes:
                try:
                    input()
                except EOFError:
                    pass
    print(
        "\nDone. A motor that did not spin is an ESC or wiring fault; "
        "one that turns the wrong way needs two of its three ESC wires swapped."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
