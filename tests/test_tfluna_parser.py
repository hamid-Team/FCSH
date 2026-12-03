"""Tests for code/tfluna_parser.py -- the TF-Luna frame parser.

read_tfluna() takes the serial port as an argument, so the parser can be driven
with a byte queue and no hardware. The frames below are built by the test from
the datasheet layout (0x59 0x59, distance, amplitude, temperature, checksum),
so a change to the parser's byte offsets fails here.

Run:  pytest tests/test_tfluna_parser.py -v
"""

import struct
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "code"))

import tfluna_parser as tp  # noqa: E402


class ByteStream:
    """Minimal stand-in for a serial port: returns queued bytes."""

    def __init__(self, data=b""):
        self._data = data

    def read(self, n=1):
        out, self._data = self._data[:n], self._data[n:]
        return out


def make_frame(distance_cm=150, amplitude=800, temp_raw=0, corrupt=False):
    """Build a TF-Luna frame exactly as the datasheet lays it out.

    Layout: 0x59 0x59 | distance (u16 LE) | amplitude (u16 LE) |
    temperature raw (u16 LE) | checksum. That is 9 bytes: the header, a
    six-byte payload and one checksum byte.
    """
    payload = struct.pack("<HHH", distance_cm, amplitude, temp_raw)
    assert len(payload) == 6
    frame = b"\x59\x59" + payload
    assert len(frame) == 8
    checksum = sum(frame[:8]) & 0xFF
    if corrupt:
        checksum = (checksum + 1) & 0xFF
    return frame + bytes([checksum])


def test_parses_a_valid_frame():
    out = tp.read_tfluna(ByteStream(make_frame()))
    assert out is not None
    assert out["distance_m"] == pytest.approx(1.50, abs=1e-6)
    assert out["signal_amp"] == 800


def test_temperature_conversion():
    # Datasheet: temperature_C = raw / 8 - 256.
    out = tp.read_tfluna(ByteStream(make_frame(temp_raw=256 * 8)))
    assert out["temperature_c"] == pytest.approx(0.0, abs=1e-6)


def test_temperature_at_25_celsius():
    raw = (25.0 + 256.0) * 8
    out = tp.read_tfluna(ByteStream(make_frame(temp_raw=int(raw))))
    assert out["temperature_c"] == pytest.approx(25.0, abs=0.2)


def test_bad_checksum_is_rejected():
    assert tp.read_tfluna(ByteStream(make_frame(corrupt=True))) is None


def test_short_frame_is_rejected():
    # Header only, then the stream ends before the payload is complete.
    assert tp.read_tfluna(ByteStream(b"\x59\x59\x01\x02")) is None


def test_leading_garbage_is_skipped():
    stream = ByteStream(b"\x00\x11\x22" + make_frame(distance_cm=200))
    out = tp.read_tfluna(stream)
    assert out is not None and out["distance_m"] == pytest.approx(2.00)


def test_finds_the_second_frame_after_a_corrupt_one():
    good = make_frame(distance_cm=333)
    stream = ByteStream(make_frame(corrupt=True) + good)
    first = tp.read_tfluna(stream)
    assert first is None, "the corrupt frame must be refused"
    second = tp.read_tfluna(stream)
    assert second is not None, "the following good frame must still parse"
    assert second["distance_m"] == pytest.approx(3.33)


def test_distance_is_reported_in_metres_not_centimetres():
    out = tp.read_tfluna(ByteStream(make_frame(distance_cm=50)))
    assert out["distance_m"] == pytest.approx(0.5)


def test_known_constants():
    assert tp.BAUD_RATE == 115200
