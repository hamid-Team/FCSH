#!/usr/bin/env python3
"""Find which /dev/ttyUSB* is the AT command port.

The A7670's USB interfaces are assigned in an order that is NOT stable across
enumerations. Observed on this airframe, two days apart:

  * after one boot: AT answered on /dev/ttyUSB2
  * after the next:  /dev/ttyUSB2 emitted a PPP data stream (HDLC flag 0x7e,
                     then 0x21 0x45 = IPv4), and AT answered on /dev/ttyUSB1

Every tool that hard-coded ttyUSB2 therefore reported a "hung modem" when the
modem was perfectly healthy and listening on a different port. That is what
produced days of "Connect script failed" against a working module.

This probe asks each port for its identity and reports which one answered, so
callers can use a discovered port instead of a guessed one.

Usage:
    sudo python3 find_at_port.py            # probe all, print a table
    sudo python3 find_at_port.py --quiet    # print only the port path
"""

import os
import subprocess
import sys

PORTS = [f"/dev/ttyUSB{i}" for i in range(4)]


def probe(dev, cmd="ATI", baud=115200, wait=3):
    """Ask one port for its identity. Returns (text, reason).

    Uses `stty` plus shell redirection rather than termios: this driver returns
    EINVAL from tcsetattr when the port is already configured, while `stty`
    succeeds in practice. The command is a real AT query, not a write and hope:
    only a reply containing SIMCOM/A7670 or OK counts as an AT port.
    """
    if not os.path.exists(dev):
        return None, "absent"
    script = (
        f"stty -F {dev} {baud} raw -echo 2>/dev/null; "
        f"printf '{cmd}\\r' > {dev}; "
        f"timeout {wait} dd if={dev} bs=1 count=256 2>/dev/null"
    )
    try:
        out = subprocess.run(
            ["sh", "-c", script], capture_output=True, text=True, timeout=wait + 4
        ).stdout
    except (OSError, subprocess.SubprocessError) as e:
        return None, f"{e.__class__.__name__}"
    up = out.upper()
    if "SIMCOM" in up or "A7670" in up or "OK" in up:
        return out.strip(), ""
    if "\x7e" in out or out.startswith("~"):
        return None, "PPP data session (0x7e HDLC flag)"
    return None, "no AT reply"


def query(dev, cmd, baud=115200, wait=3):
    """Send one AT command to a known AT port and return its reply text."""
    script = (
        f"stty -F {dev} {baud} raw -echo 2>/dev/null; "
        f"printf '{cmd}\\r' > {dev}; "
        f"timeout {wait} dd if={dev} bs=1 count=512 2>/dev/null"
    )
    try:
        return subprocess.run(
            ["sh", "-c", script], capture_output=True, text=True, timeout=wait + 4
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def data_ports(at_port=None):
    """Ports that are emitting a PPP stream (HDLC 0x7e + IPv4 0x21 0x45).

    A modem with an active PDP session hands the data to one interface, and its
    AT interpreter refuses ATD*99# while that call exists. Knowing which port is
    carrying data lets the caller attach to it rather than dial again.
    """
    out = []
    for dev in PORTS:
        if not os.path.exists(dev) or dev == at_port:
            continue
        script = f"timeout 2 dd if={dev} bs=1 count=16 2>/dev/null | od -An -tx1"
        try:
            r = subprocess.run(
                ["sh", "-c", script], capture_output=True, text=True, timeout=6
            ).stdout
        except (OSError, subprocess.SubprocessError):
            continue
        hexs = r.split()
        if len(hexs) >= 3 and hexs[0] in ("7e", "7f") and hexs[1] == "21" and hexs[2] == "45":
            out.append(dev)
    return out


def existing_session(at_port):
    """Return (attached, address, data_ports) for the modem's current PDP state."""
    if not at_port:
        return False, "", []
    act = query(at_port, "AT+CGACT?")
    attached = "1,1" in act
    addr = ""
    if attached:
        paddr = query(at_port, "AT+CGPADDR=1")
        for line in paddr.splitlines():
            if "CGPADDR" in line and "," in line:
                cand = line.split(",", 1)[1].strip().strip('"')
                if cand.count(".") == 3:
                    addr = cand
                    break
    return attached, addr, data_ports(at_port)


def find_at_port():
    """Path of the first port that answers AT, or None."""
    for dev in PORTS:
        text, _ = probe(dev)
        if text:
            return dev
    return None


def main():
    quiet = "--quiet" in sys.argv
    if not quiet:
        for dev in PORTS:
            text, why = probe(dev)
            if text:
                first = text.splitlines()[0][:60] if text.splitlines() else text[:60]
                print(f"  {dev}: AT ANSWERS -- {first!r}")
            else:
                print(f"  {dev}: {why}")
    found = find_at_port()
    if not quiet and found:
        attached, addr, dp = existing_session(found)
        print(f"  PDP: {'ACTIVE ' + addr if attached else 'not active'}")
        print(f"  data port(s): {', '.join(dp) if dp else 'none detected'}")
    if quiet:
        if found:
            print(found)
    else:
        print(f"\nAT port: {found or 'NOT FOUND'}")
    return 0 if found else 1


if __name__ == "__main__":
    sys.exit(main())
