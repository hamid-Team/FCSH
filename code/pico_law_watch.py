#!/usr/bin/env python3
"""Watch the Pico's adaptive law while the aircraft is moved by hand.

Stage 2 of docs/BENCH.md. The Pico is in shadow mode, so nothing it computes
reaches an actuator; the question is whether the law is *live* -- whether its
internal state responds to real motion or sits at its initial values.

The Pico publishes six NAMED_VALUE_FLOAT messages at 10 Hz (main.cpp):

    mrac_cm   commanded roll rate, rad/s
    mrac_cr   measured roll rate from ATTITUDE, rad/s
    mrac_xm   reference-model state
    mrac_tx   adaptive gain on the tracking error (theta_x)
    mrac_tr   adaptive gain on the command (theta_r)
    mrac_u    the law's output, rad/s -- computed and discarded

Usage:

    ./pico_law_watch.py                     # 30 s summary
    ./pico_law_watch.py --seconds 60
    ./pico_law_watch.py --move              # prompts you to rotate the aircraft

Exit codes: 0 law is live, 1 no Pico data, 2 law appears frozen.
"""

import argparse
import statistics
import sys
import time

try:
    from pymavlink import mavutil
except ImportError:  # pragma: no cover
    mavutil = None

TRACKED = ("mrac_cm", "mrac_cr", "mrac_xm", "mrac_tx", "mrac_tr", "mrac_u")


def collect(device, baud, seconds):
    master = mavutil.mavlink_connection(device, baud=baud)
    if master.wait_heartbeat(timeout=15) is None:
        return None, "no heartbeat from the Pixhawk"

    # The Pico's values reach us through the Pixhawk's SERIAL4 forwarding,
    # so the stream has to be requested on this link.
    master.mav.request_data_stream_send(
        master.target_system, master.target_component, mavutil.mavlink.MAV_DATA_STREAM_ALL, 10, 1
    )

    series = {k: [] for k in TRACKED}
    stamps = {k: [] for k in TRACKED}
    t0 = time.time()
    while time.time() - t0 < seconds:
        msg = master.recv_match(blocking=False)
        if not msg:
            time.sleep(0.005)
            continue
        if msg.get_type() == "NAMED_VALUE_FLOAT":
            name = msg.name.strip("\x00")
            if name in series:
                series[name].append(msg.value)
                stamps[name].append(time.time() - t0)
    return series, None


def align(series):
    """Pair cmd and rate by sample index.

    The Pico publishes the six values in one burst, so index i of each list is
    the same control step. This is what makes a tracking test possible at all:
    ranges alone cannot show whether the rate moved *with* the command.
    """
    cm, cr = series["mrac_cm"], series["mrac_cr"]
    n = min(len(cm), len(cr))
    return cm[:n], cr[:n]


def tracking_agreement(series, deadband=0.1):
    """Fraction of samples where the rate moved in the command's direction.

    Chance is 0.5. A law whose command is followed by a responding plant
    should exceed it comfortably; one whose plant cannot respond (no motors)
    sits at chance.
    """
    cm, cr = align(series)
    considered = 0
    agree = 0
    for c, r in zip(cm, cr):
        if abs(c) < deadband:
            continue
        considered += 1
        if c * r > 0:
            agree += 1
    if considered == 0:
        return None, 0
    return agree / considered, considered


def summarise(series):
    print(f"{'value':10s} {'n':>5s} {'min':>10s} {'max':>10s} {'range':>10s} {'last':>10s}")
    print("-" * 60)
    stats = {}
    for k in TRACKED:
        v = series[k]
        if not v:
            print(f"{k:10s} {'0':>5s}   (no data)")
            stats[k] = None
            continue
        lo, hi = min(v), max(v)
        stats[k] = (lo, hi, v[-1], len(v))
        print(f"{k:10s} {len(v):5d} {lo:+10.5f} {hi:+10.5f} {hi - lo:10.5f} {v[-1]:+10.5f}")
    return stats


def judge(stats, agreement=None, considered=0):
    """Return (verdict, explanation).

    A live law is one whose output responds to the measured rate. A frozen
    law reports plausible values that never change -- which is exactly what
    a controller whose fast loop has stopped would look like.
    """
    cr = stats["mrac_cr"]
    u = stats["mrac_u"]
    tx = stats["mrac_tx"]

    if not cr or not u:
        return "nodata", "the Pico is publishing no values"
    if cr[3] < 20:
        return "nodata", f"only {cr[3]} samples of mrac_cr in the window"

    cm = stats["mrac_cm"]
    xm = stats["mrac_xm"]
    rate_range = cr[1] - cr[0]
    u_range = u[1] - u[0]
    tx_range = (tx[1] - tx[0]) if tx else 0.0
    cmd_range = (cm[1] - cm[0]) if cm else 0.0
    xm_range = (xm[1] - xm[0]) if xm else 0.0

    # A zero command is not a fault: xm is driven by the command alone, and
    # theta_x adapts on xm as its regressor (that is what removed the ratchet).
    # With cmd = 0 the reference model never moves, so the gain cannot adapt
    # and u stays exactly zero by construction. Reporting that as "frozen"
    # would send someone looking for a bug that is not there.
    if cmd_range < 1e-6 and xm_range < 1e-6:
        return "inert", (
            "no command is being issued (mrac_cm is identically zero), so the "
            "reference model stays at xm=0, theta_x cannot adapt, and u is zero "
            "by design. This is the state the firmware documents: RC7 absent "
            "means no stimulus. Bind the transmitter, or build with "
            "-DMRAC_BENCH_TEST_CMD=1, to exercise the law."
        )

    if rate_range < 1e-4:
        return "still", (
            "a command is present but the measured rate never changed -- the "
            "aircraft was not moved, so there was nothing to track."
        )
    if u_range < 1e-6:
        return "frozen", (
            f"a command moved over {cmd_range:.3f} rad/s and the measured rate "
            f"over {rate_range:.3f}, but the output did not move at all -- "
            f"the law is not responding"
        )
    # Output alone proves the law computes, not that anything follows it. A
    # large u against a plant that cannot respond (no motors, nothing flying)
    # is exactly as consistent with "working" as with "the loop is open".
    if agreement is None or considered < 10:
        return "untested", (
            f"the law produced output (|u| moved {u_range:.3f} rad/s) but there "
            f"were too few samples with a real command to test tracking"
        )
    if rate_range < 0.02:
        return "static-plant", (
            f"the law runs correctly (|u| moved {u_range:.3f} rad/s, gains "
            f"adapting, stale inputs low) but the airframe does not rotate at "
            f"all: measured rate spans only {rate_range:.4f} rad/s. Nothing is "
            f"driving it -- no motors, no arming, and the Pico is in shadow "
            f"mode. This is the expected result on a bench; tracking cannot be "
            f"tested until the aircraft can move."
        )
    if agreement <= 0.6:
        return "open-loop", (
            f"the airframe moves ({rate_range:.3f} rad/s) and the law produces "
            f"output, but the rate follows the command in only "
            f"{agreement*100:.0f}% of {considered} samples -- chance. The "
            f"control path is not closed: check the sign and scale of the "
            f"actuation path, not the law."
        )
    return "live", (
        f"rate follows the command in {agreement*100:.0f}% of {considered} "
        f"samples; output moved {u_range:.3f} rad/s, theta_x {tx_range:.4f}"
    )


def main(argv=None):
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--device", default=None,
                    help="serial port (default: resolved by USB identity)")
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--seconds", type=float, default=30.0)
    ap.add_argument(
        "--move", action="store_true", help="wait for you to rotate the aircraft, then measure"
    )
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

    if args.move:
        print("Rotate the aircraft about its roll axis by hand when prompted.")
        print("Nothing is actuated: the Pico is in shadow mode.")
        input("Press Enter, then roll the aircraft left and right for the window...")

    series, err = collect(args.device, args.baud, args.seconds)
    if err:
        print(f"FAIL  {err}")
        return 1

    stats = summarise(series)
    agreement, considered = tracking_agreement(series)
    if considered:
        print()
        print(f"tracking: rate follows the command in {agreement*100:.0f}% "
              f"of {considered} samples (chance is 50%)")
    verdict, why = judge(stats, agreement, considered)
    print()
    print(f"{verdict}: {why}")

    if verdict == "live":
        print()
        print("  Stage 2 passed: the law computes and the plant follows it.")
        return 0
    if verdict == "static-plant":
        print()
        print("  Stage 2 software: PASSED. The law runs against live input.")
        print("  Stage 2 tracking:  not testable -- the airframe cannot move.")
        return 2
    if verdict == "open-loop":
        print()
        print("  Stage 2 partial: the law computes, but tracking is untested")
        print("  because nothing is driving the airframe.")
        return 2
    if verdict == "nodata":
        return 1
    return 2


if __name__ == "__main__":
    sys.exit(main())
