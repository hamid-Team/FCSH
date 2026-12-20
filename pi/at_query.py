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


def _default_dev():
    """Discover the AT port rather than assuming ttyUSB2 (see find_at_port.py)."""
    import subprocess

    here = os.path.dirname(os.path.abspath(__file__))
    try:
        out = subprocess.run(
            ["python3", os.path.join(here, "find_at_port.py"), "--quiet"],
            capture_output=True,
            text=True,
            timeout=30,
        ).stdout.strip()
        return out or "/dev/ttyUSB2"
    except (OSError, subprocess.SubprocessError):
        return "/dev/ttyUSB2"


DEV = sys.argv[1] if len(sys.argv) > 1 else _default_dev()
BAUD = termios.B115200


def ask(fd, cmd, wait=2.0):
    """Send one AT command and collect the reply for `wait` seconds."""
    os.write(fd, (cmd + "\r").encode())
    out = b""
    end = time.time() + wait
    while time.time() < end:
        chunk = os.read(fd, 512)
        if chunk:
            out += chunk
            end = time.time() + 0.4
    return out.decode(errors="replace").strip()


CHECKS = [
    ("AT", "modem answers"),
    ("ATI", "module identity"),
    ("AT+CPIN?", "SIM present and unlocked"),
    ("AT+CSQ", "signal (99,99 = no signal)"),
    ("AT+CREG?", "network registration"),
    ("AT+CEREG?", "LTE registration (0,1 = home, 0,5 = roaming)"),
    ("AT+CGATT?", "attached for packet service (1 = yes)"),
    ("AT+CGACT?", "PDP context active (1,1 = yes)"),
    ('AT+QENG="servingcell"', "serving cell: band, cell id, RSRP/RSSI"),
    ("AT+CGDCONT?", "PDP context / LTE address"),
    ("AT+COPS?", "operator and access technology"),
]


def parse_servingcell(reply):
    """Turn +QENG="servingcell" into a dict.

    The SIMCom LTE layout is

        +QENG:"servingcell","<state>","<rat>","<duplex>",<mcc>,<mnc>,
              "<cell id>",<pcid>,<earfcn>,<band>,<ul bw>,<dl bw>,
              <tac>,<rsrp>,<rsrq>,<rssi>,<sinr>,...

    Older firmware may start with the state instead of the literal
    "servingcell". The parser locates the RAT token (LTE/WCDMA/GSM) instead of
    assuming an index, then reads the remaining fields *relative to it*, and
    returns {} rather than a guess when the reply is absent or short.
    """
    line = next((ln for ln in reply.splitlines() if ln.startswith("+QENG:")), "")
    if not line:
        return {}
    parts = [p.strip().strip('"') for p in line.split(":", 1)[1].split(",")]
    rat_i = next((i for i, p in enumerate(parts) if p.upper() in ("LTE", "WCDMA", "GSM")), None)
    if rat_i is None or rat_i + 6 >= len(parts):
        return {}

    def at(off):
        j = rat_i + off
        v = parts[j] if j < len(parts) else ""
        return v if v not in ("", "-") else None

    out = {"state": parts[rat_i - 1] if rat_i > 0 else None, "rat": parts[rat_i]}
    out["duplex"] = at(1)
    out["mcc"] = at(2)
    out["mnc"] = at(3)
    out["cell_id"] = at(4)
    out["pcid"] = at(5)
    out["earfcn"] = at(6)
    out["band"] = at(7)
    out["rsrp"] = at(11)
    out["rsrq"] = at(12)
    out["rssi"] = at(13)
    out["sinr"] = at(14)
    return {k: v for k, v in out.items() if v is not None}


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
            print(f"  {cmd:22s} -> {(first or '<no reply>')[:110]}   [{why}]")
            if "QENG" in cmd:
                cell = parse_servingcell(reply)
                if cell:
                    print("      parsed serving cell:", cell)
    finally:
        os.close(fd)


if __name__ == "__main__":
    main()
