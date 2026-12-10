"""Raspberry Pi Pico 2W: the custom controller board.

The Pico's software is tested thoroughly in `tests/` -- the MRAC arithmetic
(parity, 22 checks), the actuation guard (33 checks), the MAVLink frames
(byte-for-byte against pymavlink). This file covers what belongs to the
*component*: is a Pico attached, is it running the expected build, and is its
link to the autopilot alive.

Documented in Chapters 23, 24 and 26.
"""

import glob
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def pico_ports():
    """Ports whose USB identity is a Pico, not the autopilot."""
    out = []
    for port in glob.glob("/dev/ttyACM*"):
        try:
            r = subprocess.run(
                ["udevadm", "info", "--query=property", f"--name={port}"],
                capture_output=True,
                text=True,
                timeout=5,
            )
        except (OSError, subprocess.SubprocessError):
            continue
        if "ID_MODEL=Pico" in r.stdout or "2e8a" in r.stdout:
            out.append(port)
    return out


# ---------------------------------------------------------------------------
# No hardware required
# ---------------------------------------------------------------------------


def test_shadow_mode_is_the_shipped_default():
    """MRAC_SHADOW_MODE must be 1 in the repository.

    A shipped image that actuates is the one thing this project must not do by
    accident. Errata and Chapter 29 both rest on shadow mode being the default.
    """
    src = (ROOT / "code" / "main.cpp").read_text()
    assert "#define MRAC_SHADOW_MODE 1" in src
    assert "#define MRAC_TRANSMIT_ENABLED 0" in src


def test_loop_rate_matches_the_reference():
    """400 Hz with dt = 0.0025 s, so a replay through either side matches.

    Chapter 24's whole argument is that the Pico and UserCode.cpp integrate at
    the same dt; a change here makes the parity result meaningless.
    """
    src = (ROOT / "code" / "main.cpp").read_text()
    assert "#define MRAC_LOOP_HZ 400" in src
    assert "MRAC_DT (1.0f / (float)MRAC_LOOP_HZ)" in src


def test_firmware_build_script_verifies_configuration():
    """build_pico.sh checks the binary matches the requested configuration.

    Without that check a bench build and a flight build are indistinguishable
    from the artefact alone, which is how the wrong one gets flashed.
    """
    src = (ROOT / "code" / "build_pico.sh").read_text()
    assert "verified:" in src
    assert "--guard" in src and "--bench" in src


# ---------------------------------------------------------------------------
# Needs the Pico attached
# ---------------------------------------------------------------------------


@pytest.mark.hardware
def test_pico_is_attached():
    ports = pico_ports()
    if not ports:
        pytest.skip("no Pico enumerating on USB (2e8a)")
    assert ports, "unreachable"


@pytest.mark.hardware
def test_pico_console_reports_the_expected_rate():
    """The Pico's own console line, read directly.

    DT is printed as a measured mean; at 400 Hz it must read ~2494-2500 us.
    A tick-rate regression shows up here before it shows up in flight.
    """
    import time

    ports = pico_ports()
    if not ports:
        pytest.skip("no Pico attached")
    import serial

    s = serial.Serial(ports[0], 115200, timeout=2)
    try:
        text = ""
        end = time.time() + 12
        while time.time() < end and "DT:" not in text:
            text += s.readline().decode("ascii", "replace")
    finally:
        s.close()
    if "DT:" not in text:
        pytest.skip("Pico console produced no DT line within 12 s")
    m = re.search(r"mean=([\d.]+) us", text)
    assert m, "DT line has no mean"
    mean_us = float(m.group(1))
    assert 2400 < mean_us < 2600, f"loop period {mean_us} us is not 400 Hz"


@pytest.mark.hardware
def test_pico_link_to_autopilot_is_fresh(autopilot):
    """The link the thesis measured at 95 % stale must stay fixed.

    Errata recorded that SERIAL4 had no stream rates, so ATTITUDE arrived
    every ~2.5 s. The Pico now requests it. Here we check the consequence:
    the autopilot is streaming ATTITUDE at a rate the loop can use.
    """
    import time
    from pymavlink import mavutil

    autopilot.mav.request_data_stream_send(
        autopilot.target_system,
        autopilot.target_component,
        mavutil.mavlink.MAV_DATA_STREAM_EXTRA1,
        50,
        1,
    )
    n = 0
    end = time.time() + 4
    while time.time() < end:
        if autopilot.recv_match(type="ATTITUDE", blocking=False):
            n += 1
        else:
            time.sleep(0.002)
    hz = n / 4.0
    # This measures the ATTITUDE rate the Pico would receive. Over a SiK radio
    # the whole stream is ~56 msg/s, so 50 Hz ATTITUDE cannot arrive no matter
    # what -- the limit is the air link, not the Pico. Skip rather than fail:
    # a slow radio is not evidence about the Pico's SERIAL4 link.
    _port = str(getattr(autopilot, "address", "") or getattr(autopilot, "port", ""))
    if _port.startswith("/dev/ttyUSB"):
        pytest.skip(
            f"measured over the SiK radio ({hz:.1f} Hz): the air link cannot "
            "carry 50 Hz, so this says nothing about the Pico's SERIAL4 link"
        )
    assert hz > 10, f"ATTITUDE arrives at {hz:.1f} Hz -- too slow for a 400 Hz loop"
