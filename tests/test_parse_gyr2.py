"""Tests for code/parse_gyr2.py and the replay path built on it.

replay_prepare.py used to import parse_gyr2 from a hard-coded /tmp/opencode
path, and that module did not exist anywhere in the repository, so the replay
script could not run at all -- although the thesis quotes it in Chapter 16 and
Appendix A. parse_gyr2 is now a real module in code/, and these tests build a
synthetic DataFlash log to the documented layout and check the round trip.

Run:  pytest tests/test_parse_gyr2.py -v
"""

import math
import struct
import sys
from pathlib import Path

import pytest

CODE = Path(__file__).resolve().parent.parent / "code"
sys.path.insert(0, str(CODE))

import parse_gyr2 as pg  # noqa: E402
import replay_prepare as rp  # noqa: E402

HEAD = bytes([0xA3, 0x95])
GYR2_TYPE = 0x0E


def fmt_block(mtype, length, name, fmt, columns):
    """One FMT record exactly as ArduPilot writes it."""
    return (
        HEAD
        + b"\x80"
        + bytes([mtype, length])
        + name.encode().ljust(4, b"\0")
        + fmt.encode().ljust(16, b"\0")
        + columns.encode().ljust(64, b"\0")
    )


def gyr2_record(t_us, gx, gy=0.0, gz=0.0):
    payload = struct.pack("<Qfff", t_us, gx, gy, gz)
    return HEAD + bytes([GYR2_TYPE]) + payload.ljust(29, b"\0")


def make_log(samples, name="GYR2", fmt="Qfff", length=29):
    log = fmt_block(0x80, 89, "FMT", "BBnNZ", "Type,Length,Name,Format,Columns")
    log += fmt_block(GYR2_TYPE, length, name, fmt, "TimeUS,GyrX,GyrY,GyrZ")
    for row in samples:
        log += gyr2_record(*row)
    return log


# ---------------------------------------------------------------------------
# The parser
# ---------------------------------------------------------------------------


def test_parses_the_format_block():
    fmts, hdr = pg.parse_fmt_block(make_log([(1_000_000, 0.1)]))
    assert fmts[0x80][0] == "FMT"
    assert fmts[GYR2_TYPE][0] == "GYR2"
    assert hdr > 0


def test_message_type_lookup_by_name():
    fmts, _ = pg.parse_fmt_block(make_log([(1_000_000, 0.1)]))
    assert pg.message_type(fmts, "GYR2") == GYR2_TYPE
    assert pg.message_type(fmts, "NOPE") is None


def test_decodes_every_record():
    log = make_log([(1_000_000, 0.5, 0.1, -0.2), (1_002_500, -0.25, 0.0, 0.0)])
    fmts, hdr = pg.parse_fmt_block(log)
    rows = [pg.decode("Qfff", p) for t, p in pg.records(log, fmts, hdr) if t == GYR2_TYPE]
    assert len(rows) == 2
    assert rows[0][0] == 1_000_000
    assert rows[0][1] == pytest.approx(0.5)


def test_scaled_formats_apply_their_scale():
    # 'c' is int16 * 100, so 1234 counts is 12.34.
    value = pg.decode("ch", struct.pack("<hh", 1234, -5))
    assert value[0] == pytest.approx(12.34)
    assert value[1] == -5


def test_lat_lon_scale():
    # 'L' is int32 * 1e-7 degrees.
    (lat,) = pg.decode("L", struct.pack("<i", 473_977_000))
    assert lat == pytest.approx(47.3977, abs=1e-6)


def test_strings_are_stripped_of_nul_padding():
    (name,) = pg.decode("n", b"AB\x00\x00")
    assert name == "AB"


def test_short_payload_is_an_error():
    with pytest.raises(pg.LogFormatError):
        pg.decode("Qfff", b"\x00\x00")


def test_rejects_a_file_that_is_not_a_log():
    with pytest.raises(pg.LogFormatError):
        pg.parse_fmt_block(b"this is not a dataflash log" * 10)


def test_truncated_log_does_not_raise():
    # A log cut mid-record must yield what it can, not crash the replay.
    log = make_log([(1_000_000, 0.1), (1_002_500, 0.2)])
    fmts, hdr = pg.parse_fmt_block(log)
    cut = log[: -(len(log) - (len(log) - 10))]
    got = list(pg.records(cut, fmts, hdr))
    assert len(got) == 1


# ---------------------------------------------------------------------------
# The replay path on top of it
# ---------------------------------------------------------------------------


def test_load_gyr2_reads_the_records(tmp_path):
    log = make_log([(1_000_000, 0.5), (1_002_500, 0.6), (1_005_000, 0.7)])
    path = tmp_path / "log.bin"
    path.write_bytes(log)
    ts, gx, rejected = rp.load_gyr2(str(path))
    assert len(ts) == 3 and len(gx) == 3
    assert ts[0] == pytest.approx(1.0)
    assert rejected == 0


def test_load_gyr2_returns_the_roll_axis_not_pitch(tmp_path):
    """GyrX (roll) is index 1; GyrY (pitch) is index 2.

    The script read index 2 while calling it gx, so this pins the axis.
    """
    log = make_log([
        (1_000_000, 0.5, 9.0),   # roll 0.5, pitch 9.0
        (1_002_500, 0.6, 8.0),
    ])
    path = tmp_path / "log.bin"
    path.write_bytes(log)
    ts, gx, _ = rp.load_gyr2(str(path))
    assert gx == pytest.approx([0.5, 0.6]), "replay must use GyrX, not GyrY"


def test_load_gyr2_rejects_out_of_range_samples(tmp_path):
    # A sample beyond GYR2 full scale is a corrupt record, not motion.
    # The roll axis (GyrX) is the one the replay uses.
    log = make_log([(1_000_000, 0.5), (1_002_500, 999.0), (1_005_000, 0.7)])
    path = tmp_path / "log.bin"
    path.write_bytes(log)
    ts, gx, rejected = rp.load_gyr2(str(path))
    assert rejected == 1
    assert len(ts) == 2


def test_load_gyr2_without_gyr2_raises(tmp_path):
    log = fmt_block(0x80, 89, "FMT", "BBnNZ", "x")
    path = tmp_path / "log.bin"
    path.write_bytes(log)
    with pytest.raises(SystemExit):
        rp.load_gyr2(str(path))


def test_resample_lands_on_an_exact_400_hz_grid():
    ts = [0.0, 0.0025, 0.005, 0.0075, 0.010]
    gx = [0.0, 1.0, 2.0, 3.0, 4.0]
    out_t, out_x = rp.resample(ts, gx, start=0.0, end=0.010, hz=400.0)
    assert len(out_t) == len(out_x) > 2
    steps = [b - a for a, b in zip(out_t, out_t[1:])]
    for s in steps:
        assert s == pytest.approx(0.0025, abs=1e-12)


def test_resample_interpolates_between_samples():
    ts = [0.0, 0.0025]
    gx = [0.0, 1.0]
    out_t, out_x = rp.resample(ts, gx, start=0.0, end=0.0025, hz=800.0)
    # The 800 Hz grid has a point at 0.00125, halfway in value.
    mids = [x for t, x in zip(out_t, out_x) if abs(t - 0.00125) < 1e-9]
    assert mids and mids[0] == pytest.approx(0.5, abs=0.01)


def test_resample_returns_nothing_for_an_empty_window():
    assert rp.resample([0.0, 1.0], [0.0, 1.0], start=5.0, end=6.0) == ([], [])


def test_find_window_returns_a_valid_span():
    n = 2000
    ts = [i * 0.0025 for i in range(n)]
    gx = [0.0] * n
    for i in range(800, 1200):
        gx[i] = 1.0  # 1 s of strong roll, well over the threshold
    start, end = rp.find_window(ts, gx)
    assert end > start
    assert 0.0 <= start < end <= ts[-1]


def test_target_rate_is_400_hz():
    assert rp.TARGET_HZ == 400.0
