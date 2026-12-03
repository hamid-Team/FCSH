"""Tests for code/motor_mixing.py -- the Pico's ESC output.

This module imports `machine`, which exists only on the Pico, so before the
`machine` fake in conftest.py it could not be imported on a laptop at all and
had no tests. With the fake it can be, and the property that matters most is a
safety property: **disarmed, every ESC must output exactly 1000 us**.

Run:  pytest tests/test_motor_mixing.py -v
"""

import importlib
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "code"))

ARM_MIN_US = 1000
ARM_MAX_US = 2000
PWM_PERIOD_US = 20000  # 50 Hz


@pytest.fixture
def mm(machine_module):
    """Import motor_mixing with a fake `machine` in place."""
    sys.modules.pop("motor_mixing", None)
    module = importlib.import_module("motor_mixing")
    return module


def duty_to_us(duty, period_us=PWM_PERIOD_US):
    """Invert motor_mixing's duty_u16 encoding back to microseconds."""
    return duty * period_us / 65535


def pulses_us(mm):
    """The current pulse width of each of the four ESCs, in microseconds.

    Reads mm.escs rather than the recorder list, because the module holds its
    own ESC instances and re-writing them does not create new ones.
    """
    return [duty_to_us(e.duty) for e in mm.escs]


# ---------------------------------------------------------------------------
# Safety: the property that must never break
# ---------------------------------------------------------------------------


def test_disarmed_outputs_minimum_throttle_on_every_esc(mm, pwm_recorder):
    mm.mix_and_output(0.5, 0.3, -0.2, 0.1, armed=False)
    assert len(pwm_recorder) == 4, "expected four ESC outputs"
    for esc in pwm_recorder:
        assert duty_to_us(esc.duty) == pytest.approx(ARM_MIN_US, abs=1.0), (
            "a disarmed ESC must output 1000 us"
        )


def test_disarmed_ignores_command_inputs(mm, pwm_recorder):
    # Even at full stick, disarmed is disarmed.
    mm.mix_and_output(1.0, 1.0, 1.0, 1.0, armed=False)
    for esc in pwm_recorder:
        assert duty_to_us(esc.duty) == pytest.approx(ARM_MIN_US, abs=1.0)


# ---------------------------------------------------------------------------
# Mixing geometry
# ---------------------------------------------------------------------------


def test_four_escs_at_fifty_hertz(mm, pwm_recorder):
    mm.mix_and_output(0.5, 0.0, 0.0, 0.0, armed=True)
    assert len(pwm_recorder) == 4
    for esc in pwm_recorder:
        assert esc.frequency == 50


def test_pure_thrust_raises_all_motors_equally(mm, pwm_recorder):
    mm.mix_and_output(0.5, 0.0, 0.0, 0.0, armed=True)
    us = pulses_us(mm)
    assert max(us) - min(us) < 1.0, f"pure thrust should be symmetric, got {us}"


def test_roll_is_antisymmetric(mm, pwm_recorder):
    # A pure roll must raise two motors and lower two by the same amount.
    mm.mix_and_output(0.5, 0.0, 0.0, 0.0, armed=True)
    neutral = pulses_us(mm)

    mm.mix_and_output(0.5, 0.2, 0.0, 0.0, armed=True)
    rolled = pulses_us(mm)

    delta = [r - n for r, n in zip(rolled, neutral)]
    raised = [d for d in delta if d > 0.5]
    lowered = [d for d in delta if d < -0.5]
    assert len(raised) == 2 and len(lowered) == 2, f"deltas {delta}"
    assert sum(raised) == pytest.approx(-sum(lowered), rel=0.02)


def test_output_never_leaves_the_pulse_range(mm, pwm_recorder):
    for thrust in (0.0, 0.5, 1.0):
        for tx in (-1.0, 0.0, 1.0):
            mm.mix_and_output(thrust, tx, tx, tx, armed=True)
            for us in pulses_us(mm):
                # One LSB of the 16-bit duty is 20000/65535 = 0.31 us, so the
                # decoded value can sit just outside the nominal range.
                assert ARM_MIN_US - 1 <= us <= ARM_MAX_US + 1, (
                    f"thrust={thrust} tx={tx} gave {us:.1f} us"
                )


def test_more_thrust_gives_more_pulse(mm, pwm_recorder):
    mm.mix_and_output(0.3, 0.0, 0.0, 0.0, armed=True)
    low = pulses_us(mm)[0]
    mm.mix_and_output(0.7, 0.0, 0.0, 0.0, armed=True)
    high = pulses_us(mm)[0]
    assert high > low
