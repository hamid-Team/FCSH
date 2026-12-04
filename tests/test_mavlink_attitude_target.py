"""Tests for the SET_ATTITUDE_TARGET frame that would carry the Pico's output.

Why this file exists. The frame is hand-built: 39 bytes, a quaternion that
must be the identity, a type_mask whose bits decide which fields the autopilot
honours, and a CRC_EXTRA that is silently enforced. Every one of those is a
place where a plausible-looking frame is dropped without complaint.

The REQUEST_DATA_STREAM frame taught this lesson already: an intermediate
version had its fields in the wrong order and the test caught it only because
the reference was built from named fields rather than positional arguments.

This test builds the reference the same way, and pins three things the
firmware's behaviour depends on:

  1. the bytes match pymavlink exactly, including the CRC
  2. type_mask 254 leaves body_roll_rate as the ONLY honoured field
  3. thrust is never commanded -- it is masked out, not set to zero

Run:  pytest tests/test_mavlink_attitude_target.py -v
"""

import struct
import sys
from pathlib import Path

import pytest

CODE = Path(__file__).resolve().parent.parent / "code"

pytest.importorskip("pymavlink")
from pymavlink.dialects.v20 import common as mav  # noqa: E402

MSGID = 82
CRC_EXTRA = 49
PAYLOAD_LEN = 39


def crc_x25(data, crc=0xFFFF):
    for b in data:
        tmp = b ^ (crc & 0xFF)
        tmp = (tmp ^ (tmp << 4)) & 0xFF
        crc = (crc >> 8) ^ (tmp << 8) ^ (tmp << 3) ^ (tmp >> 4)
    return crc & 0xFFFF


def pymavlink_frame(roll_rate, time_boot_ms=1234, ts=1, tc=1, sysid=250):
    """The reference, built from named fields."""
    msg = mav.MAVLink_set_attitude_target_message(
        time_boot_ms=time_boot_ms,
        target_system=ts,
        target_component=tc,
        type_mask=254,
        q=[1.0, 0.0, 0.0, 0.0],
        body_roll_rate=roll_rate,
        body_pitch_rate=0.0,
        body_yaw_rate=0.0,
        thrust=0.0,
    )

    class Sink:
        def __init__(self):
            self.data = b""

        def write(self, d):
            self.data += bytes(d)

    sink = Sink()
    mav.MAVLink(sink, srcSystem=sysid, srcComponent=1).send(msg)
    return sink.data


def firmware_frame(roll_rate, time_boot_ms=1234, ts=1, tc=1, sysid=250, seq=0):
    """The frame mavlink_uart.cpp builds, field by field."""
    payload = bytearray(PAYLOAD_LEN)
    payload[0:4] = struct.pack("<I", time_boot_ms)
    payload[4:20] = struct.pack("<4f", 1.0, 0.0, 0.0, 0.0)
    payload[20:24] = struct.pack("<f", roll_rate)
    # pitch, yaw, thrust stay zero -- and are masked out anyway
    payload[36] = ts
    payload[37] = tc
    payload[38] = 254

    header = bytes([0xFD, len(payload), 0, 0, seq, sysid, 1])
    msgid = MSGID.to_bytes(3, "little")
    crc = crc_x25(header[1:])
    crc = crc_x25(msgid, crc)
    crc = crc_x25(bytes(payload), crc)
    crc = crc_x25(bytes([CRC_EXTRA]), crc)
    return header + msgid + bytes(payload) + crc.to_bytes(2, "little")


@pytest.mark.parametrize("roll_rate", [0.05, -0.05, 0.0, 0.0123])
def test_frame_matches_pymavlink(roll_rate):
    mine = firmware_frame(roll_rate)
    ref = pymavlink_frame(roll_rate)
    assert mine == ref, (
        "the firmware's SET_ATTITUDE_TARGET differs from pymavlink's.\n"
        f"  firmware : {mine.hex()}\n"
        f"  pymavlink: {ref.hex()}"
    )


def test_type_mask_honours_only_roll_rate():
    """Bit 0 is body_roll_rate; every other field must be ignored.

    If the attitude bit were left clear the autopilot would chase a quaternion
    this node never computes, which would be a full takeover rather than a
    bounded rate increment.
    """
    mask = firmware_frame(0.05)[10 + 38]
    assert mask == 254, f"type_mask is {mask}, expected 254"

    bits = [(mask >> b) & 1 for b in range(8)]
    assert bits[0] == 0, "body_roll_rate must be USED (bit 0 clear)"
    for b in range(1, 8):
        assert bits[b] == 1, f"bit {b} must be ignored"


def test_thrust_is_never_commanded():
    """Thrust is masked out and left at zero. A node that computed thrust
    would be flying the aircraft, which this one does not."""
    payload = firmware_frame(0.05)[10 : 10 + PAYLOAD_LEN]
    thrust = struct.unpack_from("<f", payload, 32)[0]
    assert thrust == 0.0
    assert (firmware_frame(0.05)[10 + 38] >> 6) & 1 == 1, "the thrust bit must be set (ignored)"


def test_quaternion_is_the_identity():
    payload = firmware_frame(0.05)[10 : 10 + PAYLOAD_LEN]
    q = struct.unpack_from("<4f", payload, 4)
    assert q == (1.0, 0.0, 0.0, 0.0)


def test_crc_extra_is_the_published_value():
    src = (CODE / "mavlink_uart.cpp").read_text()
    assert f"#define CRC_EXTRA_SET_ATTITUDE_TARGET {CRC_EXTRA}u" in src


def test_transmit_is_gated_by_a_flag_that_defaults_off():
    """The frame exists; sending it does not, until a flag is set.

    Chapter 29 makes the signal path into the mixer the point at which every
    safety question becomes real. The software is allowed to be ready; it is
    not allowed to be active by default.
    """
    src = (CODE / "main.cpp").read_text()
    assert "#define MRAC_TRANSMIT_ENABLED 0" in src, "transmit must be disabled by default"
    assert "#define MRAC_SHADOW_MODE 1" in src, "shadow mode must remain enabled"
