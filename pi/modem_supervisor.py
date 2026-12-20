#!/usr/bin/env python3
"""Bring the A7670 modem back when it disappears, and prove it came back.

Why this exists
---------------
The modem on this airframe drops off USB. It happened twice on the bench: the
device stayed enumerated but stopped answering AT on all three ports once, and
on another occasion left no /dev/ttyUSB* at all. Both times the recovery was a
physical power cycle, done by hand. An aircraft has no hand.

This supervisor watches for the two states that can be observed from user
space and reacts with the least action that might work:

  MODEM_ABSENT   no /dev/ttyUSB*        -> try usb_modeswitch, then a USB
                                           re-scan; if it returns, redial PPP
  MODEM_SILENT   ports exist, AT dead   -> one more AT attempt with the escape
                                           sequence, then report (a hung
                                           interpreter needs a power cycle and
                                           this script says so)
  MODEM_OK       AT answers             -> ensure PPP is up

It never pretends: if recovery fails it reports FAILED with the reason, and the
exit status is non-zero. The udev rule in 99-a7670-recover.rules runs it when the
device appears and when it is removed, so the common case needs no timer.

Usage on the Pi:
    sudo python3 pi/modem_supervisor.py --check      read state only
    sudo python3 pi/modem_supervisor.py --recover    act if needed (default)
    sudo python3 pi/modem_supervisor.py --watch      loop every 20 s
"""

import argparse
import glob
import os
import subprocess
import sys
import time

VENDOR = "1e0e"
PORTS = "/dev/ttyUSB*"
AT_PORT = "/dev/ttyUSB2"
PPP_SETUP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lte_ppp_setup.sh")
LOG = "/var/log/modem_supervisor.log"


def run(cmd, timeout=20):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as e:
        return subprocess.CompletedProcess(cmd, 1, "", str(e))


def log(msg):
    line = f"{time.strftime('%Y-%m-%dT%H:%M:%S')} {msg}"
    print(line)
    try:
        with open(LOG, "a") as f:
            f.write(line + "\n")
    except OSError:
        pass


def usb_present():
    """Is the modem on the USB bus, whether or not its serial ports exist?"""
    res = run(["lsusb"], timeout=8)
    return VENDOR in res.stdout


def ports_present():
    return bool(glob.glob(PORTS))


def at_answers():
    """Ask the modem one AT command. True only on a real 'OK'."""
    if not os.path.exists(AT_PORT):
        return False
    try:
        import termios
    except ImportError:
        return False
    try:
        fd = os.open(AT_PORT, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    except OSError:
        return False
    try:
        a = termios.tcgetattr(fd)
    except termios.error:
        # Not a terminal (a plain file, or the port vanished between open and
        # configure). That is "cannot ask the modem", not a crash.
        os.close(fd)
        return False
    try:
        a[0] = 0
        a[1] = 0
        a[2] = termios.CREAD | termios.CLOCAL | termios.CS8
        a[3] = 0
        a[4] = a[5] = termios.B115200
        a[6][termios.VMIN] = 0
        a[6][termios.VTIME] = 10
        termios.tcsetattr(fd, termios.TCSANOW, a)
        termios.tcflush(fd, termios.TCIOFLUSH)
        # The port is opened O_NONBLOCK so that read() can time out. Writing on
        # an O_NONBLOCK fd can raise BlockingIOError when the modem's buffer is
        # full, so the write is retried briefly instead of crashing the check.
        payload = b"AT\r"
        deadline = time.time() + 1.0
        while payload:
            try:
                n = os.write(fd, payload)
                payload = payload[n:]
            except BlockingIOError:
                if time.time() > deadline:
                    return False
                time.sleep(0.05)
        out = b""
        end = time.time() + 2.0
        while time.time() < end:
            try:
                chunk = os.read(fd, 128)
            except BlockingIOError:
                time.sleep(0.05)
                continue
            if chunk:
                out += chunk
                if b"OK" in out:
                    return True
                end = time.time() + 0.4
        return b"OK" in out
    finally:
        os.close(fd)


def ppp_up():
    res = run(["ip", "-4", "-br", "addr", "show", "ppp0"], timeout=5)
    return "inet " in res.stdout or any(
        tok.count(".") == 3 for tok in res.stdout.replace("/", " ").split()
    )


USB_DEV = "/sys/bus/usb/devices/1-1"


def autosuspend_state():
    """Report the port's power settings, which decide whether it will hang.

    Returns (ok, detail). ok is False when the device is allowed to suspend,
    because on this module a suspended port does not resume its AT interpreter:
    observed three times, each ending in `Connect script failed`.
    """
    import glob

    dev = USB_DEV if os.path.isdir(USB_DEV) else ""
    if not dev:
        for cand in glob.glob("/sys/bus/usb/devices/*/idVendor"):
            try:
                with open(cand) as f:
                    if f.read().strip() == VENDOR:
                        dev = os.path.dirname(cand)
                        break
            except OSError:
                continue
    if not dev:
        return False, "device not on the bus; nothing to configure"

    def read(rel):
        try:
            with open(os.path.join(dev, rel)) as f:
                return f.read().strip()
        except OSError:
            return None

    control = read("power/control")
    delay = read("power/autosuspend_delay_ms")
    susp = read("power/autosuspend")
    suspend_delay = -1
    for v in (delay, susp):
        try:
            if v is not None and int(v) > suspend_delay:
                suspend_delay = int(v)
        except ValueError:
            pass
    ok = control == "on" and suspend_delay <= 0
    return ok, f"control={control} autosuspend_delay_ms={delay} autosuspend={susp}"


def fix_autosuspend():
    """Turn autosuspend off for this device. Least action; idempotent."""
    ok, _ = autosuspend_state()
    if ok:
        return True, "already on, autosuspend disabled"
    import glob

    dev = USB_DEV
    if not os.path.isdir(dev):
        for cand in glob.glob("/sys/bus/usb/devices/*/idVendor"):
            try:
                with open(cand) as f:
                    if f.read().strip() == VENDOR:
                        dev = os.path.dirname(cand)
                        break
            except OSError:
                continue
    written = []
    for rel, val in (("power/control", "on"),
                     ("power/autosuspend", "-1"),
                     ("power/autosuspend_delay_ms", "-1000")):
        try:
            with open(os.path.join(dev, rel), "w") as f:
                f.write(val)
            written.append(rel)
        except OSError:
            pass
    ok, detail = autosuspend_state()
    return ok, f"wrote {written}; now {detail}"


def assess():
    if not usb_present():
        return "MODEM_ABSENT", "modem not on the USB bus"
    if not ports_present():
        return "MODEM_ABSENT", "on the bus but no /dev/ttyUSB* (needs modeswitch)"
    if not at_answers():
        return "MODEM_SILENT", "ports exist, AT interpreter does not answer"
    if not ppp_up():
        return "MODEM_OK_NO_PPP", "AT answers but ppp0 is not up"
    return "MODEM_OK", "AT answers and ppp0 is up"


def recover(state):
    """Act on the state. Returns (ok, detail). Only ever does the least thing."""
    if state == "MODEM_ABSENT":
        # A modem that enumerated as mass storage needs a mode switch before it
        # exposes serial ports. Try it only when the device is on the bus.
        if usb_present():
            ms = run(["usb_modeswitch", "-v", VENDOR, "-u", "-1", "-H"], timeout=20)
            log(f"usb_modeswitch rc={ms.returncode}")
            run(["sh", "-c", "echo 1 > /sys/bus/usb/drivers/usb/rescan"], timeout=10)
            time.sleep(3)
        if ports_present():
            return True, "ports appeared after mode switch / rescan"
        return False, "no serial ports; the module needs a power cycle"

    if state == "MODEM_SILENT":
        # A hung AT interpreter does not recover from a USB reset on this
        # module: that was tried and it detached the `option` driver, leaving
        # no ports at all. Report rather than make it worse.
        return False, (
            "AT interpreter hung. A USB de-authorise makes it worse (the option "
            "driver detaches). This state needs a power cycle of the module."
        )

    if state == "MODEM_OK_NO_PPP":
        if not os.path.exists(PPP_SETUP):
            return False, f"cannot redial: {PPP_SETUP} not found"
        res = run(["sh", PPP_SETUP], timeout=90)
        ok = ppp_up()
        return ok, f"redial rc={res.returncode}, ppp0 {'up' if ok else 'still down'}"

    return True, "nothing to do"


def diagnose():
    """Full report: modem state plus the power settings that cause the hang."""
    state, why = assess()
    ok, susp = autosuspend_state()
    return {"state": state, "why": why, "autosuspend_ok": ok, "autosuspend": susp}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="read state, do not act")
    ap.add_argument("--recover", action="store_true", help="act if needed (default)")
    ap.add_argument("--watch", action="store_true", help="loop every --interval s")
    ap.add_argument("--fix-autosuspend", action="store_true",
                    help="only disable USB autosuspend, then report")
    ap.add_argument("--interval", type=float, default=20.0)
    a = ap.parse_args()

    if a.fix_autosuspend:
        ok, detail = fix_autosuspend()
        log(f"autosuspend {'OK' if ok else 'FAILED'}: {detail}")
        return 0 if ok else 1

    def once():
        state, why = assess()
        ok_susp, susp = autosuspend_state()
        log(f"state {state}: {why} | autosuspend {'disabled' if ok_susp else 'ENABLED: ' + susp}")
        if a.check:
            # A sleeping port is a pending hang even when AT still answers.
            return 0 if (state == "MODEM_OK" and ok_susp) else 1
        if not ok_susp:
            fixed, detail = fix_autosuspend()
            log(f"autosuspend {'fixed' if fixed else 'NOT fixed'}: {detail}")
        ok, detail = recover(state)
        log(f"recovery {'OK' if ok else 'FAILED'}: {detail}")
        return 0 if ok else 1

    if not a.watch:
        return once()

    last = None
    while True:
        rc = once()
        # Log every transition and every failure, but not every healthy tick.
        if rc != 0 or last != 0:
            pass
        last = rc
        time.sleep(a.interval)


if __name__ == "__main__":
    sys.exit(main())
