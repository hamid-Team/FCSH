"""Shared fixtures and hardware fakes for the test suite.

Why this file exists: several modules in this repository import hardware-only
packages (`machine` on the Pico, `serial` on the Pi) or would otherwise need a
radio attached. None of the *logic* in those modules depends on the hardware --
only the calls into it do. So the hardware is faked here, once, and the logic
is tested for real.

The rule this follows is the repository's own: a test either verifies something
or prints SKIP. Faking a radio to make a test pass would be the vacuous pass
the thesis forbids; faking the *binding* to a radio so the arithmetic can be
checked is not.

Nothing in this file changes behaviour of the modules under test.
"""

import sys
import types

import pytest

# --------------------------------------------------------------------------
# machine -- MicroPython on the Pico. Replaced by a recorder so that PWM duty
# values can be asserted after a call.
# --------------------------------------------------------------------------


class FakePWM:
    """Records the duty cycle it is given, so tests can read it back."""

    instances = []

    def __init__(self, pin):
        self.pin = pin
        self.frequency = None
        self.duty = None
        FakePWM.instances.append(self)

    def freq(self, hz):
        self.frequency = hz

    def duty_u16(self, value):
        self.duty = value


def _make_machine():
    m = types.ModuleType("machine")
    m.Pin = lambda number: number
    m.PWM = FakePWM
    return m


@pytest.fixture
def machine_module(monkeypatch):
    """Install a fake `machine` module for the duration of one test."""
    FakePWM.instances.clear()
    fake = _make_machine()
    monkeypatch.setitem(sys.modules, "machine", fake)
    return fake


@pytest.fixture
def pwm_recorder(machine_module):
    """Reset and return the list of FakePWM instances created by a test."""
    return FakePWM.instances


# --------------------------------------------------------------------------
# serial -- pyserial on the Pi. Replaced by a scriptable stub.
# --------------------------------------------------------------------------


class FakeSerial:
    """A serial port that returns queued bytes and records writes."""

    def __init__(self, *args, **kwargs):
        self.written = b""
        self._read = b""
        self.is_open = True

    def queue(self, data: bytes):
        self._read += data
        return self

    def read(self, n=1):
        chunk, self._read = self._read[:n], self._read[n:]
        return chunk

    @property
    def in_waiting(self):
        return len(self._read)

    def write(self, data):
        self.written += data
        return len(data)

    def close(self):
        self.is_open = False

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


@pytest.fixture
def fake_serial(monkeypatch):
    """Install a fake pyserial `Serial` constructor; returns the stub class."""
    import serial

    monkeypatch.setattr(serial, "Serial", FakeSerial)
    return FakeSerial


# --------------------------------------------------------------------------
# Paths
# --------------------------------------------------------------------------


@pytest.fixture(scope="session")
def repo_root():
    """Absolute path to the repository root."""
    from pathlib import Path

    return Path(__file__).resolve().parent.parent


@pytest.fixture(scope="session")
def code_dir(repo_root):
    return repo_root / "code"


@pytest.fixture(scope="session")
def data_dir(repo_root):
    return repo_root / "data"
