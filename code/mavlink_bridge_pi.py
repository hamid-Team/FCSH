#!/usr/bin/env python3
"""Relay MAVLink from the Pixhawk (SERIAL2) over LTE and to a local GCS.

History / why this file was rewritten
-------------------------------------
The previous version logged

    [*] Opening Pico UART /dev/ttyS0 @ 57600
    [*] MAVLink connection ready

but that "ready" was false. `mavutil.mavlink_connection()` only *constructs*
an object; it does not open the port and does not prove anything is arriving.
Three separate faults were hidden behind that message:

  1. /dev/ttyS0 on a Pi Zero 2 W is the mini-UART alias. With
     `enable_uart=1` + `dtoverlay=disable-bt` the reliable PL011 port is
     /dev/ttyAMA0, and /dev/serial0 is the friendly name for it. Using
     ttyS0 gives a link that is sometimes garbled and sometimes silent.
  2. 57600 baud does not match the Pixhawk. SERIAL2_BAUD is set to 921
     (= 921600 baud) so the companion link can carry the full telemetry set.
  3. Nothing was ever verified. A dead RX wire and a live one produced the
     same log output.

This version waits for a real HEARTBEAT before reporting ready, and fails
loudly if none arrives. It also ignores the Pico (sysid 250), which is a
separate MAVLink node on SERIAL4, so a heartbeat from the wrong device
cannot be mistaken for the autopilot being present.
"""

import os
import socket
import sys
import threading
import time

# /dev/serial0 is the stable alias for the enabled PL011 UART (GPIO14/15).
# Prefer it over ttyAMA0/ttyS0 so the name does not depend on the board.
MAVLINK_PORT = os.environ.get("MAVLINK_PORT", "/dev/serial0")
MAVLINK_BAUD = int(os.environ.get("MAVLINK_BAUD", 921600))

CLOUD_HOST = os.environ.get("CLOUD_GCS", "")
CLOUD_PORT = int(os.environ.get("CLOUD_GCS_PORT", 14550))
LOCAL_PORT = int(os.environ.get("LOCAL_GCS_PORT", 14551))
LTE_BIND_IP = os.environ.get("LTE_BIND_IP", "192.168.0.100")

HEARTBEAT_TIMEOUT_S = float(os.environ.get("HEARTBEAT_TIMEOUT_S", 20))
PICO_SYSID = 250  # the Pico MRAC node; not the autopilot
PI_SYSID = 251  # this bridge


def pi_to_cloud(mav):
    if not CLOUD_HOST:
        print("[!] CLOUD_GCS not set - cloud forwarder disabled")
        return
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.bind((LTE_BIND_IP, 0))
    except OSError:
        sock.bind(("", 0))
    while True:
        msg = mav.recv_match(blocking=True)
        if msg:
            sock.sendto(msg.get_msgbuf(), (CLOUD_HOST, CLOUD_PORT))


def pi_to_local(mav):
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    while True:
        msg = mav.recv_match(blocking=True)
        if msg:
            sock.sendto(msg.get_msgbuf(), ("127.0.0.1", LOCAL_PORT))


def wait_for_autopilot(mav, timeout_s):
    """Block until a heartbeat from something other than the Pico arrives.

    Returns the heartbeat message, or None on timeout. This is the check the
    old version was missing: without it, "connection ready" proves nothing.
    """
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        msg = mav.recv_match(type="HEARTBEAT", blocking=True, timeout=1)
        if msg is None:
            continue
        if msg.get_srcSystem() == PICO_SYSID:
            continue  # the Pico, not the flight controller
        return msg
    return None


def main():
    try:
        from pymavlink import mavutil
    except ImportError:
        raise SystemExit("pymavlink missing: pip3 install pymavlink")

    print(f"[*] Opening {MAVLINK_PORT} @ {MAVLINK_BAUD}")
    mav = mavutil.mavlink_connection(
        MAVLINK_PORT,
        baud=MAVLINK_BAUD,
        dialect="ardupilotmega",
        source_system=PI_SYSID,
    )

    print(f"[*] Waiting for a heartbeat (timeout {HEARTBEAT_TIMEOUT_S:.0f} s)")
    hb = wait_for_autopilot(mav, HEARTBEAT_TIMEOUT_S)
    if hb is None:
        print("[!] No heartbeat. The link is NOT working.")
        print("[!] Check: wiring (TX/RX crossed), GND connected,")
        print("[!]        SERIAL2_BAUD on the Pixhawk, and that the Pixhawk is on.")
        return 1

    sysid = hb.get_srcSystem()
    print(
        f"[+] Heartbeat from sysid {sysid} "
        f"(type {hb.type}, autopilot {hb.autopilot}) - link is up"
    )

    # Tell the autopilot who we are so it streams to a known target.
    mav.target_system = sysid
    mav.target_component = hb.get_srcComponent()

    t1 = threading.Thread(target=pi_to_cloud, args=(mav,), daemon=True)
    t2 = threading.Thread(target=pi_to_local, args=(mav,), daemon=True)
    t1.start()
    t2.start()
    print("[*] Bridge running. Ctrl+C to stop.")

    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("\n[*] Stopping bridge...")
    finally:
        mav.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
