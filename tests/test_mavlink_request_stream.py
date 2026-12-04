"""Tests for the REQUEST_DATA_STREAM frame the Pico sends on startup.

Why this file exists. SERIAL4 on this airframe has no SR4_* stream-rate
parameters, so the port sends heartbeats and little else; measured on the
aircraft the control loop found fresh input on only ~5% of iterations. The
Pico therefore asks for ATTITUDE itself, with a hand-built MAVLink frame.

A hand-built frame is exactly the kind of code that fails silently: a wrong
field order or CRC_EXTRA byte produces a frame the autopilot drops without
complaint, and the symptom is indistinguishable from "the link is quiet".

Writing this test caught a real error in the other direction: an intermediate
version of the firmware reordered the payload after comparing against a
pymavlink frame that had itself been built with the wrong argument order. The
reference here is built from named fields, and the frame is compared byte for
byte including its CRC.

Run:  pytest tests/test_mavlink_request_stream.py -v
"""

import struct
import sys
from pathlib import Path

import pytest

CODE = Path(__file__).resolve().parent.parent / "code"

pytest.importorskip("pymavlink")
from pymavlink.dialects.v20 import common as mav  # noqa: E402

MSGID_REQUEST_DATA_STREAM = 66
CRC_EXTRA = 148


def crc_x25(data, crc=0xFFFF):
    for b in data:
        tmp = b ^ (crc & 0xFF)
        tmp = (tmp ^ (tmp << 4)) & 0xFF
        crc = (crc >> 8) ^ (tmp << 8) ^ (tmp << 3) ^ (tmp >> 4)
    return crc & 0xFFFF


def pymavlink_frame(rate_hz, stream_id, start=1, sysid=250):
    """The reference: built from named fields, never from positional args."""
    msg = mav.MAVLink_request_data_stream_message(0, 0, 0, 0, 0)
    msg.req_message_rate = rate_hz
    msg.target_system = 0
    msg.target_component = 0
    msg.req_stream_id = stream_id
    msg.start_stop = start

    class Sink:
        def __init__(self):
            self.data = b""

        def write(self, d):
            self.data += bytes(d)

    sink = Sink()
    link = mav.MAVLink(sink, srcSystem=sysid, srcComponent=0)
    link.send(msg)
    return sink.data


def firmware_frame(rate_hz, stream_id, start=1, sysid=250, seq=0):
    """The frame mavlink_uart.cpp builds, reproduced here field by field."""
    payload = bytes(
        [
            rate_hz & 0xFF,
            (rate_hz >> 8) & 0xFF,  # req_message_rate, u16 LE
            0,  # target_system (broadcast)
            0,  # target_component
            stream_id,  # req_stream_id
            start,  # start_stop
        ]
    )
    header = bytes([0xFD, len(payload), 0, 0, seq, sysid, 0])
    msgid = MSGID_REQUEST_DATA_STREAM.to_bytes(3, "little")
    crc = crc_x25(header[1:])
    crc = crc_x25(msgid, crc)
    crc = crc_x25(payload, crc)
    crc = crc_x25(bytes([CRC_EXTRA]), crc)
    return header + msgid + payload + crc.to_bytes(2, "little")


@pytest.mark.parametrize("rate_hz,stream_id", [(50, 10), (10, 10), (50, 0)])
def test_frame_matches_pymavlink(rate_hz, stream_id):
    mine = firmware_frame(rate_hz, stream_id)
    ref = pymavlink_frame(rate_hz, stream_id)
    assert mine == ref, (
        f"the firmware's frame differs from pymavlink's.\n"
        f"  firmware : {mine.hex()}\n"
        f"  pymavlink: {ref.hex()}"
    )


def test_field_order_is_rate_first():
    """The u16 rate comes first on the wire; the five u8 fields follow.

    This is the error an intermediate version of the firmware introduced after
    a bad reference, so it is asserted explicitly rather than left implicit in
    the byte comparison above.
    """
    frame = firmware_frame(50, 10)
    payload = frame[10:16]
    rate, ts, tc, stream, start = struct.unpack("<HBBBB", payload)
    assert (rate, ts, tc, stream, start) == (50, 0, 0, 10, 1)


def test_crc_extra_is_the_published_value():
    """CRC_EXTRA is defined in the firmware as a literal; the MAVLink headers
    publish it. A mismatch drops every frame silently."""
    src = (CODE / "mavlink_uart.cpp").read_text()
    assert f"#define CRC_EXTRA_REQUEST_DATA_STREAM {CRC_EXTRA}u" in src


def test_firmware_sends_the_request_at_startup():
    """A frame that is never sent is no better than a wrong one."""
    src = (CODE / "main.cpp").read_text()
    assert "mavlink_request_stream(" in src, "main.cpp never calls mavlink_request_stream"
    # MAV_DATA_STREAM_EXTRA1 = 10 carries ATTITUDE.
    assert "mavlink_request_stream(10u" in src
