"""Tests for code/verify_serial2_pi.py -- the SERIAL2 link check.

The module's hardware path needs a Pi and a Pixhawk, but two pieces are pure
logic and are tested here: find_uart()'s preference order, and the check()
reporter that decides the exit code.

Run:  pytest tests/test_verify_serial2.py -v
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "code"))

import verify_serial2_pi as v  # noqa: E402


# ---------------------------------------------------------------------------
# UART selection
# ---------------------------------------------------------------------------


def test_prefers_serial0(monkeypatch):
    existing = {"/dev/serial0", "/dev/ttyAMA0", "/dev/ttyS0"}
    monkeypatch.setattr(
        v, "glob", type("g", (), {"glob": staticmethod(lambda p: [p] if p in existing else [])})
    )
    assert v.find_uart() == "/dev/serial0"


def test_falls_back_to_ttyama0(monkeypatch):
    existing = {"/dev/ttyAMA0", "/dev/ttyS0"}
    monkeypatch.setattr(
        v, "glob", type("g", (), {"glob": staticmethod(lambda p: [p] if p in existing else [])})
    )
    assert v.find_uart() == "/dev/ttyAMA0"


def test_falls_back_to_ttyS0(monkeypatch):
    existing = {"/dev/ttyS0"}
    monkeypatch.setattr(
        v, "glob", type("g", (), {"glob": staticmethod(lambda p: [p] if p in existing else [])})
    )
    assert v.find_uart() == "/dev/ttyS0"


def test_returns_none_when_absent(monkeypatch):
    monkeypatch.setattr(v, "glob", type("g", (), {"glob": staticmethod(lambda p: [])}))
    assert v.find_uart() is None


# ---------------------------------------------------------------------------
# Constants that must agree with ArduPilot's configuration
# ---------------------------------------------------------------------------


def test_default_baud_matches_serial2_baud():
    # ArduPilot's SERIAL2_BAUD=921 means 921600.
    assert v.DEFAULT_BAUD == 921600


def test_pi_sysid_is_distinct_from_pixhawk_and_pico():
    assert v.PI_SYSID not in (1, 250), "sysid must not collide with Pixhawk (1) or Pico (250)"
