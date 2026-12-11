"""Tests for code/identify_plant.py -- the plant fit, on a known plant.

Chapter 29 section 2 says the airframe model was never measured. The tool that
would measure it is only worth having if it recovers a plant it is fed, so the
test builds a synthetic DataFlash log from a first-order plant with a chosen
gain and time constant, and checks the fit returns them.

This does not prove the method is unbiased on real closed-loop data -- the tool
says as much in its own output -- it proves the arithmetic.

Run:  pytest tests/test_identify_plant.py -v
"""

import math
import struct
import sys
from pathlib import Path

import pytest

CODE = Path(__file__).resolve().parent.parent / "code"
sys.path.insert(0, str(CODE))

import identify_plant as ip  # noqa: E402

HEAD = bytes([0xA3, 0x95])
GYR2_TYPE = 0x0E
RATE_TYPE = 0x05


def fmt_block(mtype, length, name, fmt, columns):
    return (
        HEAD
        + b"\x80"
        + bytes([mtype, length])
        + name.encode().ljust(4, b"\0")
        + fmt.encode().ljust(16, b"\0")
        + columns.encode().ljust(64, b"\0")
    )


def make_log(tau_s, k, seconds=6.0, amp=0.6, hz=400.0):
    """A first-order plant driven by a step, written as a DataFlash log.

    The plant is integrated at the loop rate so the samples are what the
    firmware would see, not an analytic curve.
    """
    dt = 1.0 / hz
    n = int(seconds * hz)
    a = tau_s / (tau_s + dt)
    b = k * dt / (tau_s + dt)

    log = fmt_block(0x80, 89, "FMT", "BBnNZ", "Type,Length,Name,Format,Columns")
    # Real firmware formats, taken from log 347's own FMT block:
    #   GYR2 is QQfff -> TimeUS, SampleUS, GyrX, GyrY, GyrZ
    #   RATE is ...   -> TimeUS, RDes, R, ...
    # The synthetic log must match the aircraft or it tests the old bug.
    log += fmt_block(GYR2_TYPE, struct.calcsize("<QQfff"), "GYR2",
                     "QQfff", "TimeUS,SampleUS,GyrX,GyrY,GyrZ")
    log += fmt_block(RATE_TYPE, struct.calcsize("<Qff"), "RATE",
                     "Qff", "TimeUS,RDes,R")

    w = 0.0
    u_prev = 0.0
    for i in range(n):
        t_us = int(i * dt * 1e6)
        # Step at 1 s, held after that.
        u = amp if i * dt >= 1.0 else 0.0
        w = a * w + b * u_prev
        u_prev = u
        log += HEAD + bytes([GYR2_TYPE]) + struct.pack("<QQfff", t_us, t_us, w, 0.0, 0.0)
        log += HEAD + bytes([RATE_TYPE]) + struct.pack("<Qff", t_us, math.degrees(u), 0.0)
    return log


@pytest.mark.parametrize(
    "tau_s,k",
    [
        (0.020, 1.0),
        (0.040, 0.8),
        (0.060, 1.2),
    ],
)
def test_recovers_a_known_plant(tmp_path, tau_s, k):
    path = tmp_path / "log.bin"
    path.write_bytes(make_log(tau_s, k))

    measured, command, source, err = ip.load_roll_rate_and_input(str(path))
    assert err is None, err
    (t_g, w) = measured
    (t_u, u) = command
    assert len(t_g) > 1000

    r = ip.fit(t_g, w, t_u, u, t_u[0] + 0.5, t_u[-1])
    assert r is not None

    # The step happens at 1 s; fit from 0.5 s so the regressor sees the onset.
    assert r["tau"] == pytest.approx(tau_s, rel=0.15), (
        f"tau recovered as {r['tau']:.4f}s, expected {tau_s:.3f}s"
    )
    assert r["gain"] == pytest.approx(k, rel=0.15), (
        f"gain recovered as {r['gain']:.3f}, expected {k:.3f}"
    )
    assert r["nrmse"] < 0.2, "a clean synthetic log should fit well"


def test_reports_the_input_source(tmp_path):
    path = tmp_path / "log.bin"
    path.write_bytes(make_log(0.03, 1.0))
    _m, _c, source, err = ip.load_roll_rate_and_input(str(path))
    assert err is None
    assert "RATE.R" in source, "RATE.R is preferred over ATT.Roll"


def test_missing_gyr2_is_an_error(tmp_path):
    path = tmp_path / "log.bin"
    path.write_bytes(fmt_block(0x80, 89, "FMT", "BBnNZ", "x"))
    _m, _c, _s, err = ip.load_roll_rate_and_input(str(path))
    assert err is not None and "GYR2" in err


def test_auto_window_finds_the_step(tmp_path):
    path = tmp_path / "log.bin"
    path.write_bytes(make_log(0.03, 1.0))
    measured, command, _s, err = ip.load_roll_rate_and_input(str(path))
    assert err is None
    (t_u, u) = command
    i0, i1 = ip.find_step(t_u, u, 0.2)
    assert i1 > i0
    # The step is at 1 s and the test looks for the largest change.
    assert t_u[i0] == pytest.approx(t_u[0] + 1.0, abs=0.02)


def test_fit_refuses_a_window_with_too_few_samples():
    assert ip.fit([0.0, 0.1], [0.0, 0.1], [0.0, 0.1], [0.0, 1.0], 0.0, 0.1) is None


def test_sample_at_interpolates():
    t = [0.0, 1.0, 2.0]
    v = [0.0, 10.0, 20.0]
    assert ip.sample_at(t, v, 0.5) == pytest.approx(5.0)
    assert ip.sample_at(t, v, 1.5) == pytest.approx(15.0)
    assert ip.sample_at(t, v, -1.0) is None


def test_rate_setpoint_is_converted_from_degrees():
    """RATE.R is logged with degrees(rate_targets.x) -- see
    libraries/DataFlash/LogFile.cpp:1631. Feeding it in as radians is a factor
    of 57 wrong and made the fit index past the end of the window.

    This pins the conversion in the loader rather than trusting a comment.
    """
    import pathlib
    src = (pathlib.Path(__file__).resolve().parent.parent
           / "code" / "identify_plant.py").read_text()
    flat = " ".join(src.split())
    # the RATE branch must convert deg/s -> rad/s
    assert "math.radians" in flat
    i = flat.find("RDes")
    assert i != -1, "RATE.R is read from the RDes column on this firmware"
    window = flat[max(0, i-500):i+200]
    assert "radians" in window, (
        "RATE.R must be converted from degrees/second to radians/second"
    )


def test_series_resolves_columns_by_name():
    """GYR2 is QQfff: TimeUS, SampleUS, GyrX... Index 1 is SampleUS, a
    microsecond counter. Reading it as a rate gave a > 1 and tau = -104 s."""
    import pathlib
    src = (pathlib.Path(__file__).resolve().parent.parent
           / "code" / "identify_plant.py").read_text()
    flat = " ".join(src.split())
    assert 'cols.index(n) for n in field_names' in flat
    assert '"GyrX"' in flat and '"RDes"' in flat


def test_fit_samples_the_command_on_its_own_time_axis():
    """t and u are different lengths (230k vs 2.5k); indexing u with an index
    from t raised IndexError."""
    import pathlib
    src = (pathlib.Path(__file__).resolve().parent.parent
           / "code" / "identify_plant.py").read_text()
    flat = " ".join(src.split())
    assert "def fit(t, w, t_u, u," in flat
    assert "sample_at(t_u, u, tk)" in flat
