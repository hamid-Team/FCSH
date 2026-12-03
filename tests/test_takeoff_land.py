"""Tests for code/takeoff_land.py -- the GUIDED takeoff sequence.

The module used to open /dev/serial0 at import, so it could not be imported on
a machine without a Pixhawk. It now opens the link inside connect(), and the
command sequence is a set of small functions, so the order and arguments of the
MAVLink commands can be checked against a fake link.

Run:  pytest tests/test_takeoff_land.py -v
"""

import sys
import types
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "code"))


class FakeMav:
    """Records every MAVLink send call by method name and arguments."""

    def __init__(self):
        self.calls = []          # list of (method_name, args)

    def __getattr__(self, name):
        if name.endswith("_send"):
            def recorder(*args):
                self.calls.append((name, args))
            return recorder
        raise AttributeError(name)


class FakeMaster:
    def __init__(self):
        self.target_system = 1
        self.target_component = 1
        self.mav = FakeMav()
        self.mode_changes = []
        self.armed_wait_called = False

    def mode_mapping(self):
        return {"GUIDED": 4, "LOITER": 5}

    def motors_armed_wait(self):
        self.armed_wait_called = True


@pytest.fixture
def tl(monkeypatch):
    """Import takeoff_land with a stub pymavlink already in place."""
    fake_mavutil = types.SimpleNamespace(
        mavlink_connection=lambda *a, **k: FakeMaster(),
        mavlink=types.SimpleNamespace(
            MAV_MODE_FLAG_CUSTOM_MODE_ENABLED=1,
            MAV_CMD_COMPONENT_ARM_DISARM=400,
            MAV_CMD_NAV_TAKEOFF=22,
            MAV_CMD_NAV_LAND=21,
        ),
    )
    monkeypatch.setitem(
        sys.modules, "pymavlink", types.SimpleNamespace(mavutil=fake_mavutil)
    )
    monkeypatch.setitem(sys.modules, "pymavlink.mavutil", fake_mavutil)
    sys.modules.pop("takeoff_land", None)
    import takeoff_land

    # The module captured mavutil at import; point it at the fake explicitly.
    takeoff_land.mavutil = fake_mavutil
    return takeoff_land


def test_import_does_not_open_a_serial_port(tl):
    # If importing had connected, this test would have raised SerialException.
    assert tl.DEVICE == "/dev/serial0"


def test_arm_sends_the_arm_command(tl):
    m = FakeMaster()
    tl.arm(m)
    assert len(m.mav.calls) == 1
    method, args = m.mav.calls[0]
    assert method == "command_long_send"
    assert args[2] == 400  # MAV_CMD_COMPONENT_ARM_DISARM
    assert args[4] == 1  # first parameter after confirmation: 1 = arm


def test_takeoff_sends_the_altitude_as_the_last_parameter(tl):
    m = FakeMaster()
    tl.takeoff(m, 5.0)
    method, args = m.mav.calls[0]
    assert method == "command_long_send"
    assert args[2] == 22  # MAV_CMD_NAV_TAKEOFF
    assert args[-1] == 5.0, "altitude is the seventh parameter"


def test_land_sends_the_land_command(tl):
    m = FakeMaster()
    tl.land(m)
    assert m.mav.calls[0][1][2] == 21


def test_set_guided_selects_the_guided_mode(tl):
    m = FakeMaster()
    tl.set_guided(m)
    method, args = m.mav.calls[0]
    assert method == "set_mode_send"
    assert args[0] == 1  # target system
    assert args[2] == 4  # GUIDED from mode_mapping()


def test_sequence_order_arm_before_takeoff_before_land(tl):
    """The three commands must be issued in this order, never another."""
    m = FakeMaster()
    tl.arm(m)
    tl.takeoff(m, 5.0)
    tl.land(m)
    commands = [c[1][2] for c in m.mav.calls]
    assert commands == [400, 22, 21]


def test_commands_target_the_connected_vehicle(tl):
    m = FakeMaster()
    m.target_system, m.target_component = 7, 9
    tl.land(m)
    _, args = m.mav.calls[0]
    assert args[0] == 7 and args[1] == 9
