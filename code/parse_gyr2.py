"""Minimal reader for ArduPilot DataFlash (``.BIN``) log files.

The thesis's replay preparation needs three things from a log: the format
definitions, the message records, and a decoder for one message type. That is
the whole of what this module does, and it is written to the format as
ArduPilot's ``AP_Logger`` writes it, so the replay can be regenerated from a
log rather than from a file someone prepared by hand.

Format (ArduPilot ``libraries/AP_Logger/LogStructure.h`` and ``Logger.cpp``):

  Each message begins with three bytes:

      0xA3 0x95 <type>

  For ``type == FMT (0x80)`` the next 86 bytes define a message format:

      type (1) | length (1) | name (4, NUL-padded) | format (16, NUL-padded)
      | columns (64, comma separated, NUL-padded)

  For any other type the next ``length`` bytes are the payload, which is
  decoded according to that type's format string.

Format characters used by ArduPilot (the subset GYR2 and its siblings need):

      b  int8      B  uint8
      h  int16     H  uint16
      i  int32     I  uint32
      q  int64     Q  uint64
      f  float32   d  float64
      n  char[4]   N  char[16]
      Z  char[64]  c  int16 * 100   C  uint16 * 100
      e  int32 * 100  E  uint32 * 100
      L  int32 lat/lon * 1e7  M  uint8

The first two payload fields of most messages are ``TimeUS`` (microseconds)
and, for some, a boot/time offset; ``decode`` returns them as written.

Usage:

    from parse_gyr2 import parse_fmt_block, records, decode

    data = open("log247.bin", "rb").read()
    fmts, hdr = parse_fmt_block(data)
    for typ, payload in records(data, fmts, hdr):
        ...
"""

from __future__ import annotations

import struct

HEAD1 = 0xA3
HEAD2 = 0x95
FMT_TYPE = 0x80
FMT_LENGTH = 86

#: Struct format character for each ArduPilot format letter.
_STRUCT = {
    "b": "b",
    "B": "B",
    "h": "h",
    "H": "H",
    "i": "i",
    "I": "I",
    "q": "q",
    "Q": "Q",
    "f": "f",
    "d": "d",
    "n": "4s",
    "N": "16s",
    "Z": "64s",
    "M": "B",
    "L": "i",  # lat/lon, int32 scaled by 1e7
    "c": "h",
    "C": "H",  # * 100
    "e": "i",
    "E": "I",  # * 100
}

#: Letters whose value is scaled on decode, and by how much.
_SCALE = {
    "c": 0.01,
    "C": 0.01,
    "e": 0.01,
    "E": 0.01,
    "L": 1e-7,
}


class LogFormatError(ValueError):
    """The bytes are not a DataFlash log, or are truncated."""


def parse_fmt_block(data: bytes):
    """Return ``(formats, header_len)``.

    ``formats`` maps a message type byte to
    ``(name, fmt_string, columns_string, length)``.

    ``header_len`` is the offset of the first non-FMT record, which for a log
    written by ArduPilot is the end of the leading block of FMT messages.
    """
    if len(data) < 3:
        raise LogFormatError("file too short to be a DataFlash log")

    formats: dict[int, tuple[str, str, str, int]] = {}
    pos = 0
    n = len(data)
    header_end = 0

    while pos + 3 <= n:
        if data[pos] != HEAD1 or data[pos + 1] != HEAD2:
            # A log may start at a non-zero offset; scan forward for a head.
            nxt = data.find(bytes([HEAD1, HEAD2]), pos + 1)
            if nxt < 0:
                break
            pos = nxt
            continue
        mtype = data[pos + 2]
        if mtype != FMT_TYPE:
            break  # first real record: the FMT block has ended
        if pos + 3 + FMT_LENGTH > n:
            break
        block = data[pos + 3 : pos + 3 + FMT_LENGTH]
        fmt_type = block[0]
        length = block[1]
        name = _cstr(block[2:6])
        fmt = _cstr(block[6:22])
        columns = _cstr(block[22:86])
        formats[fmt_type] = (name, fmt, columns, length)
        pos += 3 + FMT_LENGTH
        header_end = pos

    if not formats:
        raise LogFormatError("no FMT records found: not a DataFlash log")
    return formats, header_end


def _cstr(raw: bytes) -> str:
    return raw.split(b"\x00", 1)[0].decode("ascii", "replace")


def iter_messages(data: bytes, formats, start: int = 0):
    """Yield ``(type_byte, payload_bytes)`` for every non-FMT record."""
    pos = start
    n = len(data)
    while pos + 3 <= n:
        if data[pos] != HEAD1 or data[pos + 1] != HEAD2:
            nxt = data.find(bytes([HEAD1, HEAD2]), pos + 1)
            if nxt < 0:
                return
            pos = nxt
            continue
        mtype = data[pos + 2]
        fmt = formats.get(mtype)
        if fmt is None:
            # Unknown type: we cannot know its length, so resynchronise.
            pos += 1
            continue
        length = fmt[3]
        end = pos + 3 + length
        if end > n:
            return
        payload = data[pos + 3 : end]
        pos = end
        if mtype != FMT_TYPE:
            yield mtype, payload


def records(data: bytes, formats=None, header_len=None):
    """Yield ``(type_byte, payload_bytes)``; parses the header if not given."""
    if formats is None:
        formats, header_len = parse_fmt_block(data)
    if header_len is None:
        header_len = 0
    return iter_messages(data, formats, header_len)


def decode(fmt: str, payload: bytes):
    """Decode one payload according to its format string.

    Returns a list of Python values, scaled where the format letter says so
    (``c``/``C``/``e``/``E`` by 1e-2, ``L`` by 1e-7). Strings are stripped of
    NUL padding. Trailing bytes beyond the format are ignored, which is what
    lets a message keep its declared length while gaining a field.
    """
    chars = [c for c in fmt if c in _STRUCT]
    struct_fmt = "<" + "".join(_STRUCT[c] for c in chars)
    size = struct.calcsize(struct_fmt)
    if len(payload) < size:
        raise LogFormatError(f"payload {len(payload)} bytes shorter than format needs ({size})")
    raw = struct.unpack_from(struct_fmt, payload, 0)
    out = []
    for ch, value in zip(chars, raw):
        if ch in ("n", "N", "Z"):
            out.append(value.split(b"\x00", 1)[0].decode("ascii", "replace"))
        elif ch in _SCALE:
            out.append(value * _SCALE[ch])
        else:
            out.append(value)
    return out


def message_type(formats, name: str):
    """Return the type byte whose message is called ``name``, or None."""
    for t, (n, *_rest) in formats.items():
        if n == name:
            return t
    return None
