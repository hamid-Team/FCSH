"""Tests for pi/pi_selfcheck.py -- the Pi Zero 2W pre-flight check.

The point of these tests is that the check must never turn "could not look"
into PASS. A laptop is not a Pi, so the honest verdict for the camera and
UART on one is SKIP or FAIL, never PASS.
"""

import io
import sys
from contextlib import redirect_stdout
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "pi"))

import pi_selfcheck as psc  # noqa: E402


def run(fn, *args):
    buf = io.StringIO()
    with redirect_stdout(buf):
        fn(*args)
    return buf.getvalue()


def test_report_counts_failures_but_not_skips(monkeypatch):
    monkeypatch.setattr(psc, "FAILS", 0)
    assert "PASS" in run(psc.report, "PASS", "x")
    assert "SKIP" in run(psc.report, "SKIP", "y")
    assert psc.FAILS == 0
    run(psc.report, "FAIL", "z")
    assert psc.FAILS == 1


def test_missing_uart_is_a_failure(monkeypatch):
    monkeypatch.setattr(psc, "FAILS", 0)
    monkeypatch.setattr(psc.os.path, "exists", lambda p: False)
    out = run(psc.check_uart, False)
    assert "[FAIL]" in out
    assert "does not exist" in out
    assert psc.FAILS == 1


def test_mini_uart_is_a_failure(monkeypatch):
    """ttyS0 drifts with the CPU clock: it must never be accepted."""
    monkeypatch.setattr(psc, "FAILS", 0)
    monkeypatch.setattr(psc.os.path, "exists", lambda p: True)
    monkeypatch.setattr(psc.os.path, "realpath", lambda p: "/dev/ttyS0")
    out = run(psc.check_uart, False)
    assert "mini-UART" in out
    assert "[FAIL]" in out


def test_pl011_is_accepted(monkeypatch):
    monkeypatch.setattr(psc, "FAILS", 0)
    monkeypatch.setattr(psc.os.path, "exists", lambda p: True)
    monkeypatch.setattr(psc.os.path, "realpath", lambda p: "/dev/ttyAMA0")
    monkeypatch.setattr(psc.shutil, "which", lambda name: None)
    monkeypatch.setattr(psc.Path, "read_text", lambda self, *a, **k: "console=tty1 root=/dev/sda")
    out = run(psc.check_uart, False)
    assert "[PASS] backed by the PL011" in out
    assert "no login console" in out
    assert psc.FAILS == 0


def test_serial_login_console_is_a_failure(monkeypatch):
    monkeypatch.setattr(psc, "FAILS", 0)
    monkeypatch.setattr(psc.os.path, "exists", lambda p: True)
    monkeypatch.setattr(psc.os.path, "realpath", lambda p: "/dev/ttyAMA0")
    monkeypatch.setattr(psc.shutil, "which", lambda name: None)
    monkeypatch.setattr(psc.Path, "read_text", lambda self, *a, **k: "console=serial0,115200")
    out = run(psc.check_uart, False)
    assert "no login console" in out
    assert psc.FAILS == 1


@pytest.mark.parametrize("expect", [False, True])
def test_no_camera_is_skip_unless_expected(monkeypatch, expect):
    monkeypatch.setattr(psc, "FAILS", 0)
    monkeypatch.setattr(psc.glob, "glob", lambda pattern: [])
    out = run(psc.check_camera, expect)
    assert "no /dev/video" in out
    if expect:
        assert "[FAIL]" in out
        assert psc.FAILS == 1
    else:
        assert "[SKIP]" in out
        assert psc.FAILS == 0


def test_camera_on_a_non_pi_is_not_a_pass(monkeypatch):
    """A laptop webcam must not be reported as the Pi camera working."""
    monkeypatch.setattr(psc, "FAILS", 0)
    monkeypatch.setattr(psc.glob, "glob", lambda pattern: ["/dev/video0"])
    monkeypatch.setattr(psc.Path, "exists", lambda self: False)  # no device-tree
    out = run(psc.check_camera, False)
    assert "not a Raspberry Pi" in out
    assert "[SKIP]" in out
    assert "[PASS]" not in out
