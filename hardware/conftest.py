"""Fixtures for the per-component hardware tests.

Two rules, and they are the point of this directory:

  * a test that can verify its property without the part attached must do so
    and must pass -- those are the wiring, parameter and protocol checks;
  * a test that needs the part must be marked `hardware`, so CI and a plain
    `make hw-tests` never run it, and must skip with a reason when the part is
    absent rather than passing.

Nothing here fakes a part to make a test green. A fake is used only where the
*logic* is what is being tested and the binding to hardware is the thing being
replaced -- the same rule as tests/conftest.py.
"""

import glob
import os
import re
import shutil
import subprocess
import time

import pytest

PIXHAWK_PORTS = sorted(glob.glob("/dev/ttyACM*"))
SERIAL_PORTS = sorted(glob.glob("/dev/ttyUSB*") + glob.glob("/dev/ttyACM*"))


def _which(cmd):
    return shutil.which(cmd) is not None


def autopilot_port():
    """Return the port answering as an ArduPilot autopilot, or None.

    Identified by a heartbeat, not by the device name: a Pico also enumerates
    as /dev/ttyACM*, and treating one as the other is how a session gets
    confusing.
    """
    try:
        from pymavlink import mavutil
    except ImportError:
        return None
    # A port is the autopilot when a QUADROTOR (2) heartbeat arrives, not
    # merely when a sysid-1 heartbeat does: the Pico forwards its own
    # ONBOARD_CONTROLLER (18) heartbeat through the autopilot's links, so the
    # first heartbeat on the wire is not reliably the vehicle.
    # USB candidates at 115200; SiK radios carry the same MAVLink at 57600.
    # Without the SiK fallback every hardware test silently skipped while the
    # aircraft was alive on the radio -- 2026-12-10.
    candidates = [(p, 115200) for p in PIXHAWK_PORTS] + \
                 [(p, 57600) for p in sorted(glob.glob("/dev/ttyUSB*"))]
    for port, baud in candidates:
        try:
            m = mavutil.mavlink_connection(port, baud=baud)
            found = None
            end = time.time() + 6
            while time.time() < end:
                hb = m.recv_match(type="HEARTBEAT", blocking=False)
                if hb is None:
                    time.sleep(0.05)
                    continue
                if hb.type == 2:
                    found = hb
                    break
            m.close()
            if found is not None:
                return port
        except Exception:
            continue
    return None


@pytest.fixture(scope="session")
def autopilot():
    """The autopilot connection, or skip with the reason."""
    pytest.importorskip("pymavlink")
    from pymavlink import mavutil

    port = autopilot_port()
    if port is None:
        pytest.skip("no autopilot answering a heartbeat on /dev/ttyACM* or a SiK radio")
    baud = 57600 if port.startswith("/dev/ttyUSB") else 115200
    m = mavutil.mavlink_connection(port, baud=baud)
    m.wait_heartbeat(timeout=10)
    yield m
    m.close()


@pytest.fixture(scope="session")
def param(autopilot):
    """Fetch one parameter by name, or None."""
    import time

    def _get(name):
        autopilot.mav.param_request_read_send(
            autopilot.target_system, autopilot.target_component, name.encode(), -1
        )
        end = time.time() + 3
        while time.time() < end:
            msg = autopilot.recv_match(type="PARAM_VALUE", blocking=True, timeout=1)
            if msg and msg.param_id.strip("\x00") == name:
                return msg.param_value
        return None

    return _get


@pytest.fixture(scope="session")
def status_texts(autopilot):
    """Collect STATUSTEXT for a while, as a list of strings.

    Used to read the autopilot's own verdict -- PreArm messages, sensor
    complaints -- rather than inferring it.
    """
    import time

    def _collect(seconds=8.0):
        out = []
        end = time.time() + seconds
        while time.time() < end:
            msg = autopilot.recv_match(type="STATUSTEXT", blocking=False)
            if not msg:
                time.sleep(0.02)
                continue
            out.append(msg.text.strip())
        return out

    return _collect


@pytest.fixture(scope="session")
def tool():
    """Which bench tools exist, so a test can say what it needs."""
    return {
        "hackrf_sweep": _which("hackrf_sweep"),
        "rtl_power": _which("rtl_power"),
        "picotool": _which("picotool"),
        "g++": _which("g++"),
        "ping": _which("ping"),
        "ip": _which("ip"),
    }
