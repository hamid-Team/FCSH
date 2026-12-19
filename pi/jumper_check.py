#!/usr/bin/env python3
"""Decide whether GPIO14 (TXD0) is actually connected to GPIO15 (RXD0).

Trick: drive the TX line. A UART that is transmitting toggles the pin. If a
jumper connects TX to RX, the RX path carries the same bytes back and read()
returns them. With no jumper, RX stays at the idle pull-up level and read()
returns nothing.

This is the same as loopback_test.py but reports the logic explicitly and
runs both at the requested baud and at 9600 (a wrong baud on the Pi would
still return SOMETHING, so a true 'nothing' means no electrical path).
"""

import os
import sys
import termios
import time

DEV = "/dev/serial0"
PATTERN = b"U" * 64  # simple, high bit-transition density


def probe(baud_name):
    speed = getattr(termios, baud_name)
    fd = os.open(DEV, os.O_RDWR | os.O_NOCTTY)
    try:
        a = termios.tcgetattr(fd)
        a[0] = 0
        a[1] = 0
        a[2] = termios.CREAD | termios.CLOCAL | termios.CS8
        a[3] = 0
        a[4] = speed
        a[5] = speed
        a[6][termios.VMIN] = 0
        a[6][termios.VTIME] = 3
        termios.tcsetattr(fd, termios.TCSANOW, a)
        termios.tcflush(fd, termios.TCIOFLUSH)
        os.write(fd, PATTERN)
        got = b""
        end = time.time() + 1.5
        while time.time() < end and len(got) < len(PATTERN):
            c = os.read(fd, 128)
            if c:
                got += c
        return got
    finally:
        os.close(fd)


ok_any = False
for name in ("B921600", "B9600"):
    if not hasattr(termios, name):
        continue
    got = probe(name)
    print(f"{name:8s}: sent {len(PATTERN)}, received {len(got)}")
    if got:
        ok_any = True

if ok_any:
    print("RESULT: ELECTRICAL PATH PRESENT (a jumper is fitted)")
    sys.exit(0)
print("RESULT: NO ELECTRICAL PATH on /dev/serial0")
print("        TX is not reaching RX: no jumper fitted, or pin 8 / pin 10 faulty")
sys.exit(2)
