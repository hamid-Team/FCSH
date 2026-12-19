#!/usr/bin/env python3
"""Verify the Pixhawk <-> Raspberry Pi Zero 2W MAVLink link (SERIAL5).

Run this ON THE PI ZERO. It opens the Pi's UART to the Pixhawk and proves
the link in both directions:

  1. RX: does the Pixhawk send HEARTBEATs within a few seconds?
  2. Identity: is the sender sysid 1 (Pixhawk) rather than something else?
  3. Rate sanity: are telemetry streams arriving at a plausible rate for
     the configured SERIAL5_BAUD?
  4. TX: does the Pixhawk answer a parameter request from us? A parameter
     reply proves our transmissions are being parsed, not just sent.

Exit code 0 only if all four pass.

Usage:
    ./verify_serial2_pi.py                 # auto-detect the UART device
    ./verify_serial2_pi.py /dev/serial0
    ./verify_serial2_pi.py /dev/ttyAMA0 --baud 921600
"""

import argparse
import glob
import os
import sys
import time

try:
    from pymavlink import mavutil
except ImportError:  # pragma: no cover - exercised only without pymavlink
    # Not sys.exit(): importing this module must not kill the caller. The
    # hardware path below requires pymavlink, and main() reports its absence.
    mavutil = None


DEFAULT_BAUD = 921600  # must equal SERIAL5_BAUD (ArduPilot '921')
# The Pi is on the SERIAL 4/5 connector, firmware SERIAL5. It was on
# SERIAL2 until the remap of 2026-12-18; SERIAL2 now carries the SiK.
SERIAL_PARAM = "SERIAL5_BAUD"
PI_SYSID = 251  # distinct from Pixhawk (1) and Pico (250)


def _holder(dev):
    """Name the process holding `dev`, or None.

    Uses `fuser`, which is in psmisc and present on Raspberry Pi OS. If fuser
    is missing this returns None and the port is opened anyway; a missing tool
    must not turn a real check into a refusal.
    """
    import subprocess

    real = glob.glob(dev)
    target = real[0] if real else dev
    try:
        out = subprocess.run(
            ["fuser", target], capture_output=True, text=True, timeout=3
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    if not out:
        return None
    return "pid " + out.replace(" ", ", pid ")


def find_uart():
    """Pick the Pi's primary UART, preferring the stable /dev/serial0 link."""
    for p in ("/dev/serial0", "/dev/ttyAMA0", "/dev/ttyS0"):
        if glob.glob(p):
            return p
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("device", nargs="?", help="UART device (default: auto)")
    ap.add_argument("--baud", type=int, default=DEFAULT_BAUD)
    args = ap.parse_args()

    if mavutil is None:
        sys.exit("pymavlink missing:  pip3 install --user pymavlink")

    # This verifier is the Pi-side LINK CHECK, which passes only when the FC
    # answers. Running it unattended in CI cannot check a link, so it skips.
    if os.environ.get("CI") and not args.device:
        print("SKIP: no hardware in CI; pymavlink is mocked, not a real UART")
        return 0

    dev = args.device or find_uart()
    if not dev:
        sys.exit("No UART device found. Expected /dev/serial0 or /dev/ttyAMA0.")

    # A serial port has exactly one reader. If mavlink-router holds it, the
    # second reader gets "device reports readiness to read but returned no
    # data" -- an exception that reads like a hardware fault but is only port
    # contention. Refuse early and say what to do, rather than crash.
    holder = _holder(dev)
    if holder:
        print(f"REFUSED: {dev} is held by {holder}.")
        print("  A serial port has one reader. Stop the router, run this, then")
        print("  start it again:")
        print("    sudo systemctl stop mavlink-router")
        print(f"    sudo python3 {sys.argv[0]} {dev} --baud {args.baud}")
        print("    sudo systemctl start mavlink-router")
        return 2

    print(f"device : {dev}")
    print(f"baud   : {args.baud}")

    fails = 0

    def check(ok, msg):
        nonlocal fails
        print(f"  [{'PASS' if ok else 'FAIL'}] {msg}")
        if not ok:
            fails += 1
        return ok

    m = mavutil.mavlink_connection(
        dev,
        baud=args.baud,
        dialect="ardupilotmega",
        source_system=PI_SYSID,
        # A second opener must fail cleanly rather than race the first.
        autoreconnect=False,
    )

    # ---- 1. receive a heartbeat ------------------------------------------
    print("\n1. RX: waiting for a heartbeat (the Pixhawk streams these at 1 Hz)")
    hb = m.wait_heartbeat(timeout=15)
    if not check(hb is not None, "heartbeat received"):
        m.close()
        sys.exit(1)

    sysid = hb.get_srcSystem()
    compid = hb.get_srcComponent()
    # A pymavlink connection exposes the protocol object as `mav`, not
    # `mavlink`; the old attribute name raised AttributeError the first time
    # this ran against a real port. The source system is set so that frames we
    # send are attributed to the Pi (251), not to the autopilot.
    m.mav.srcSystem = PI_SYSID
    m.target_system = sysid
    m.target_component = compid

    # ---- 2. identity -----------------------------------------------------
    is_fc = sysid == 1 and hb.type == mavutil.mavlink.MAV_TYPE_QUADROTOR
    print(f"\n2. Identity: sysid={sysid} compid={compid} type={hb.type}")
    print("   (expect the autopilot: sysid 1, type 2 = MAV_TYPE_QUADROTOR)")
    # A companion node (e.g. the Pico at 250, type 18) would be wrong here.
    check(is_fc, "sender is the Pixhawk autopilot")

    # ---- 3. stream rate --------------------------------------------------
    print("\n3. Rates over 3 s (sanity: streams should be regular, not sporadic)")
    from collections import Counter

    counts = Counter()
    end = time.time() + 3.0
    while time.time() < end:
        msg = m.recv_match(blocking=True, timeout=1)
        if msg is not None:
            counts[msg.get_type()] += 1
    for name, n in counts.most_common(8):
        print(f"     {name:22s} {n:5d}  ({n / 3.0:.1f} Hz)")
    check(sum(counts.values()) > 20, "telemetry is flowing")

    # ---- 4. transmit and get an answer -----------------------------------
    print("\n4. TX: sending a PARAM_REQUEST_READ and waiting for the reply")
    print("   (a reply proves our frames are being received and parsed)")
    got = []
    m.mav.param_request_read_send(sysid, compid, SERIAL_PARAM.encode(), -1)
    end = time.time() + 8.0
    while time.time() < end and not got:
        msg = m.recv_match(type="PARAM_VALUE", blocking=True, timeout=2)
        if msg is not None:
            pid = msg.param_id
            if isinstance(pid, (bytes, bytearray)):
                pid = pid.decode()
            got.append((pid.rstrip("\x00"), msg.param_value))
    m.close()

    for pid, val in got:
        print(f"     reply: {pid} = {val}")
    ok = any(p == SERIAL_PARAM for p, _ in got)
    check(ok, "Pixhawk answered on the Pi's TX")
    if ok:
        v = [x for p, x in got if p == SERIAL_PARAM][0]
        expect = args.baud / 1000.0
        check(
            abs(v - expect) < 0.5,
            f"{SERIAL_PARAM} on the FC ({v}) matches this link ({expect})",
        )

    print(f"\n{'ALL CHECKS PASSED' if fails == 0 else f'{fails} CHECK(S) FAILED'}")
    return 0 if fails == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
