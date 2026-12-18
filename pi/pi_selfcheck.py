#!/usr/bin/env python3
"""Pre-flight check for the Raspberry Pi Zero 2W, run ON THE PI.

Answers, without the Pixhawk attached, the three questions that decide whether
the companion can work at all:

  1. Is /dev/serial0 the PL011 (ttyAMA0), and is it free of a login console?
     ttyS0 (mini-UART) drifts with the CPU clock and must not be used.
  2. Is a camera present as /dev/video0, and does it actually deliver a frame?
     Opening the device is not evidence; one decoded frame is.
  3. Are the Python pieces the scripts need importable in this interpreter?

Every check prints PASS, FAIL or SKIP. SKIP means the check could not run
(no camera attached, no OpenCV) and never counts as a pass. Exit code 0 only
when no check FAILed.

Usage on the Pi:
    python3 pi/pi_selfcheck.py
    python3 pi/pi_selfcheck.py --expect-camera     # treat a missing camera as FAIL
"""

import argparse
import glob
import os
import shutil
import subprocess
import sys
from pathlib import Path

FAILS = 0


def report(verdict, name, detail=""):
    global FAILS
    if verdict == "FAIL":
        FAILS += 1
    print(f"  [{verdict:4s}] {name}" + (f" -- {detail}" if detail else ""))


def check_uart(expect_camera):  # noqa: ARG001
    print("\n1. Serial port")
    dev = "/dev/serial0"
    if not os.path.exists(dev):
        report("FAIL", dev, "does not exist")
        return
    real = os.path.realpath(dev)
    report("PASS", f"{dev} exists", real)
    if real.endswith("ttyAMA0"):
        report("PASS", "backed by the PL011 (ttyAMA0)", "stable baud with the CPU clock")
    elif real.endswith("ttyS0"):
        report(
            "FAIL",
            "backed by the mini-UART (ttyS0)",
            "baud drifts with DVFS; add dtoverlay=disable-bt and reboot",
        )
    else:
        report("FAIL", f"backed by {os.path.basename(real)}", "expected ttyAMA0")

    # The baud must also survive a divider change. The PL011 divides the
    # 48 MHz UART clock; ArduPilot at 921600 wants a whole-number divisor.
    # 48e6 / 921600 = 52.08: the Pi lands near 923077 baud, about 0.16% off,
    # inside the ~2% a UART tolerates. Reported, not asserted, since the pass
    # or fail is only meaningful against a real Pixhawk.
    try:
        base = float(Path("/sys/class/tty/ttyAMA0/device/uartclk").read_text())
        report("SKIP", "UART clock", f"{base:.0f} Hz -> {base / 921600:.2f} divisor at 921600")
    except (OSError, ValueError):
        pass

    # A login console on the UART would fight mavlink-routerd for the port.
    on_uart = False
    try:
        cmdline = Path("/proc/cmdline").read_text()
        on_uart = "console=serial0" in cmdline or "console=ttyAMA0" in cmdline
    except OSError:
        pass
    report(
        "FAIL" if on_uart else "PASS",
        "no login console on the UART",
        "remove console=serial0 from cmdline.txt" if on_uart else "",
    )

    # Who holds the port. A router reading the Pixhawk is expected; two
    # readers are not.
    holders = []
    if shutil.which("fuser"):
        out = subprocess.run(["fuser", real], capture_output=True, text=True).stdout
        holders = out.split()
    if holders:
        report("SKIP", "UART in use", f"PIDs {holders}; expected while the router runs")
    else:
        report("PASS", "UART not held by another process")


def check_camera(expect_camera):
    print("\n2. Camera")
    nodes = sorted(glob.glob("/dev/video*"))
    # A missing node is a real answer on any machine.
    if not nodes:
        report(
            "FAIL" if expect_camera else "SKIP",
            "no /dev/video* node",
            "no camera attached; camera_auto_detect=1 must be in config.txt",
        )
        return
    # On a Pi /dev/video* is the SoC camera/ISP path. On a laptop the node is
    # a webcam, which proves nothing about the imx219; PASS there would be a
    # false positive.
    if not Path("/proc/device-tree/model").exists():
        report("SKIP", "not a Raspberry Pi", f"node(s) {', '.join(nodes)} are not the Pi camera")
        return
    report("PASS", "camera node present", ", ".join(nodes))
    try:
        import cv2
    except ImportError:
        report("SKIP", "OpenCV not importable", "cannot prove a frame is decoded")
        return
    cap = cv2.VideoCapture(0)
    if not cap.isOpened():
        report(
            "FAIL",
            "OpenCV could not open /dev/video0",
            "node exists but is not usable (cable, overlay, or permissions)",
        )
        return
    ok, frame = cap.read()
    cap.release()
    if ok and frame is not None:
        h, w = frame.shape[:2]
        report("PASS", "a frame was decoded", f"{w}x{h}")
    else:
        report("FAIL", "device opened but returned no frame")


def check_python():
    print("\n3. Python pieces")
    for mod, why in (("pymavlink", "verify_serial2_pi.py"), ("cv2", "camera_stream.py")):
        try:
            __import__(mod)
            report("PASS", f"import {mod}", why)
        except ImportError:
            report("FAIL", f"import {mod}", f"needed by {why}")
    # The verifier's own module must load without touching hardware.
    here = Path(__file__).resolve().parent.parent / "code" / "verify_serial2_pi.py"
    if here.exists():
        report("PASS", "verifier present", str(here))
    else:
        report("FAIL", "verifier missing", str(here))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--expect-camera", action="store_true", help="a missing camera is a FAIL rather than a SKIP"
    )
    a = ap.parse_args()
    print(f"host: {os.uname().nodename}  {os.uname().machine}  {os.uname().release}")
    check_uart(a.expect_camera)
    check_camera(a.expect_camera)
    check_python()
    print()
    if FAILS:
        print(f"FAIL: {FAILS} check(s) failed")
        return 1
    print("no failures; SKIP items above are untested, not passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
