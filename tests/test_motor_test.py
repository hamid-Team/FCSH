"""code/motor_test.py -- the refusals that matter and the command it sends.

The safety logic is the point of this script: it must refuse to spin an armed
aircraft, refuse without a transmitter, and refuse on something that is not a
quadrotor. Those are pure decisions over a MAVLink stream, so they are tested
with the *binding* faked, exactly as tests/conftest.py explains.

What is deliberately not tested: that a motor spins. That needs an ESC, and a
fake cannot demonstrate it.
"""

import sys
import types
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "code"))


class FakeMav:
    def __init__(self):
        self.calls = []

    def __getattr__(self, name):
        if name.endswith("_send"):

            def recorder(*args):
                self.calls.append((name, args))

            return recorder
        raise AttributeError(name)


class FakeMaster:
    """Serves queued messages from one list, in order, then None."""

    def __init__(self, messages):
        self.messages = list(messages)
        self.target_system = 1
        self.target_component = 1
        self.mav = FakeMav()

    def recv_match(self, type=None, blocking=True, timeout=None):
        for i, m in enumerate(self.messages):
            if type is None or m.get_type() == type:
                return self.messages.pop(i)
        return None


def hb(**kw):
    base = dict(type=2, base_mode=0)
    base.update(kw)
    return types.SimpleNamespace(get_type=lambda: "HEARTBEAT", **base)


def rc(chancount=8):
    return types.SimpleNamespace(get_type=lambda: "RC_CHANNELS", chancount=chancount)


@pytest.fixture
def mt():
    fake_mavutil = types.SimpleNamespace(
        mavlink_connection=lambda *a, **k: None,
        mavlink=types.SimpleNamespace(MAV_CMD_COMPONENT_ARM_DISARM=400),
    )
    import importlib

    sys.modules.pop("motor_test", None)
    import motor_test

    importlib.reload(motor_test)
    motor_test.mavutil = fake_mavutil
    return motor_test


def test_preflight_accepts_a_disarmed_quadrotor_with_rc(mt):
    master = FakeMaster([hb(type=2, base_mode=0), rc(8)])
    assert mt.preflight(master) is None


def test_preflight_refuses_an_armed_aircraft(mt):
    """The whole reason this script exists. An armed aircraft is not tested."""
    master = FakeMaster([hb(type=2, base_mode=128), rc(8)])
    reason = mt.preflight(master)
    assert reason is not None
    assert "ARMED" in reason


def test_preflight_refuses_without_a_heartbeat(mt):
    assert "heartbeat" in mt.preflight(FakeMaster([]))


def test_preflight_refuses_a_non_quadrotor(mt):
    """The Pico also emits a heartbeat; spinning on it would be nonsense."""
    master = FakeMaster([hb(type=18, base_mode=0), rc(8)])
    reason = mt.preflight(master)
    assert reason is not None and "QUADROTOR" in reason


def test_preflight_refuses_without_rc_input(mt):
    master = FakeMaster([hb(type=2, base_mode=0), rc(0)])
    reason = mt.preflight(master)
    assert reason is not None and "RC input" in reason


def test_preflight_refuses_when_rc_never_arrives(mt):
    master = FakeMaster([hb(type=2, base_mode=0)])
    reason = mt.preflight(master)
    assert reason is not None and "RC input" in reason


def test_spin_sends_the_documented_motor_test_command(mt):
    master = FakeMaster([])
    mt.spin(master, 3, 8.0, 1.5)
    name, args = master.mav.calls[0]
    assert name == "command_long_send"
    # target_system, target_component, command, confirmation, p1..p7
    assert args[2] == mt.MAV_CMD_DO_MOTOR_TEST == 209
    assert args[3] == 0
    assert args[4] == 3.0  # motor number
    assert args[5] == 0.0  # throttle type: percent
    assert args[6] == 8.0  # percent
    assert args[7] == 1.5  # seconds
    assert args[8:] == (0.0, 0.0, 0.0)


def test_expected_map_matches_the_mixer():
    """Motor numbering and sense must match the airframe table the docs use."""
    import motor_test

    assert motor_test.EXPECTED[1] == ("front right", "clockwise")
    assert motor_test.EXPECTED[2] == ("rear right", "clockwise")
    assert motor_test.EXPECTED[3] == ("rear left", "counter-clockwise")
    assert motor_test.EXPECTED[4] == ("front left", "counter-clockwise")


def test_help_does_not_open_a_port(mt, monkeypatch):
    """--help must exit cleanly without touching a serial device."""
    monkeypatch.setattr(sys, "argv", ["motor_test.py", "--help"])
    with pytest.raises(SystemExit) as e:
        mt.main()
    assert e.value.code == 0
