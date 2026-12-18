#!/usr/bin/env python3
"""Query a SIMCom A7670 / BK-7670 LTE module over its AT port.

Why not stty: on this device stty prints "unable to perform all requested
operations" for the CDC ACM style port, which is cosmetic but misleads.
termios is used directly here, and every AT reply is printed.

Decides whether the modem can actually carry data:
  AT          modem responds
  ATI         identity (A7670xx, firmware, IMEI)
  AT+CPIN?    SIM present and unlocked
  AT+CSQ      signal (99,99 = no signal)
  AT+CREG?    network registration
  AT+CGDCONT? PDP context and the LTE address, if attached

Usage on the Pi:  sudo python3 at_query.py /dev/ttyUSB2
"""

import os
import sys
import termios
import time

DEV = sys.argv[1] if len(sys.argv) > 1 else "/dev/ttyUSB2"
BAUD = termios.B115200

CHECKS = [
    ("AT", "modem answers"),
    ("ATI", "module identity"),
    ("AT+CPIN?", "SIM present and unlocked"),
    ("AT+CSQ", "signal (99,99 = no signal)"),
    ("AT+CREG?", "network registration"),
    ("AT+CGDCONT?", "PDP context / LTE address"),
]


def ask(fd, cmd, wait=2.0):
    os.write(fd, (cmd + "\r").encode())
    out = b""
    end = time.time() + wait
    while time.time() < end:
        chunk = os.read(fd, 512)
        if chunk:
            out += chunk
            end = time.time() + 0.4
    return out.decode(errors="replace").strip()


def main():
    fd = os.open(DEV, os.O_RDWR | os.O_NOCTTY)
    try:
        a = termios.tcgetattr(fd)
        a[0] = 0
        a[1] = 0
        a[2] = termios.CREAD | termios.CLOCAL | termios.CS8
        a[3] = 0
        a[4] = a[5] = BAUD
        a[6][termios.VMIN] = 0
        a[6][termios.VTIME] = 5
        termios.tcsetattr(fd, termios.TCSANOW, a)
        termios.tcflush(fd, termios.TCIOFLUSH)

        print(f"port {DEV} @ 115200")
        for cmd, why in CHECKS:
            reply = ask(fd, cmd)
            first = " | ".join(x.strip() for x in reply.splitlines() if x.strip())
            print(f"  {cmd:12s} -> {(first or '<no reply>')[:110]}   [{why}]")
    finally:
        os.close(fd)


if __name__ == "__main__":
    main()
