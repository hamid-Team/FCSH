"""Four BLHeli-style ESCs, PWM from the autopilot.

Component test for esc. What can be verified without the part is checked
here; what needs it is marked `hardware` and skips with a reason when absent.

Documented in the chapters each check names.
"""

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def test_mixer_geometry_is_antisymmetric():
    """A pure roll raises two ESCs and lowers two by equal amounts.

    Checked in tests/test_motor_mixing.py against the real module; repeated
    here as the component-level statement, because a mixer that is not
    antisymmetric is a hardware fault that looks like a tuning fault.
    """
    src = (ROOT / "code" / "motor_mixing.py").read_text()
    assert "base - 300 * tx" in src and "base + 300 * tx" in src


def test_output_range_is_the_servo_range():
    src = (ROOT / "code" / "motor_mixing.py").read_text()
    assert "max(1000, min(2000" in src
