"""Tests for code/hover_analysis.py -- the hover model the thesis quotes.

Two kinds of test, and the distinction matters:

  * exact-value tests pin the numbers that appear in the thesis, so a model
    change that alters a quoted figure fails here.
  * property tests (hypothesis) assert physical invariants that must hold for
    *any* sensible input -- heavier aircraft induce more velocity, thrust
    scales with rpm squared. These catch errors no hand-written example would.

Run:  pytest tests/test_hover_analysis.py -v
"""

import math
import sys
from pathlib import Path

import pytest
from hypothesis import given, settings, strategies as st

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "code"))

import hover_analysis as ha  # noqa: E402

RADIUS = ha.Dp / 2  # 8-inch propeller


# ---------------------------------------------------------------------------
# Values the thesis quotes (Chapter 4)
# ---------------------------------------------------------------------------


def test_hover_thrust_per_motor():
    assert ha.hover_thrust_per_motor() == pytest.approx(1.4715, abs=1e-4)


def test_hover_rpm_matches_thesis():
    # Quoted: 5302.5 RPM.
    assert ha.hover_state()["N"] == pytest.approx(5302.5, rel=1e-4)


def test_hover_endurance_matches_thesis():
    # Quoted: 10.88 min.
    assert ha.hover_state()["endurance_min"] == pytest.approx(10.88, abs=0.02)


def test_hover_torque_matches_thesis():
    assert ha.hover_state()["M"] == pytest.approx(0.0207, abs=5e-4)


def test_battery_current_matches_thesis():
    assert ha.hover_state()["Ib"] == pytest.approx(6.09, abs=0.02)


# ---------------------------------------------------------------------------
# Physical sanity: these fail on a unit error, not on tuning
# ---------------------------------------------------------------------------


def test_motor_efficiency_is_physical():
    eff = ha.motor_efficiency()
    assert 0.5 < eff < 1.0, f"motor efficiency {eff} outside any physical range"


def test_esc_efficiency_is_nearly_one():
    assert 0.95 < ha.esc_efficiency() < 1.0


def test_duty_cycle_is_a_fraction():
    assert 0.0 < ha.hover_state()["sigma"] < 1.0


def test_endurance_is_minutes_not_seconds_or_hours():
    # A unit slip gives ~650 (seconds) or ~0.18 (hours); both fail this band.
    assert 5.0 < ha.hover_state()["endurance_min"] < 20.0


# ---------------------------------------------------------------------------
# Properties that must hold for any physical input
# ---------------------------------------------------------------------------


@settings(max_examples=200, deadline=None)
@given(mass_g=st.floats(300, 1500), radius=st.floats(0.06, 0.18))
def test_hover_velocity_is_positive_and_finite(mass_g, radius):
    v = ha.hover_velocity(mass_g / 1000.0, radius)
    assert math.isfinite(v) and v > 0


@settings(max_examples=150, deadline=None)
@given(mass_g=st.floats(300, 1400))
def test_hover_velocity_rises_with_mass(mass_g):
    v_light = ha.hover_velocity(mass_g / 1000.0, RADIUS)
    v_heavy = ha.hover_velocity((mass_g + 100) / 1000.0, RADIUS)
    assert v_heavy > v_light


@settings(max_examples=150, deadline=None)
@given(radius=st.floats(0.06, 0.16))
def test_hover_velocity_falls_with_disc_area(radius):
    v_small = ha.hover_velocity(0.6, radius)
    v_large = ha.hover_velocity(0.6, radius + 0.02)
    assert v_large < v_small


@settings(max_examples=150, deadline=None)
@given(rpm=st.floats(1000, 12000))
def test_thrust_rises_with_rpm(rpm):
    t1 = ha.thrust_from_rpm(rpm, RADIUS)
    t2 = ha.thrust_from_rpm(rpm + 50, RADIUS)
    assert t2 > t1


@settings(max_examples=150, deadline=None)
@given(rpm=st.floats(1500, 9000))
def test_rpm_and_thrust_are_inverses(rpm):
    # The two functions must round-trip: thrust_from_rpm inverts rpm_for_thrust.
    thrust = ha.thrust_from_rpm(rpm, RADIUS)
    assert ha.rpm_for_thrust(thrust, RADIUS) == pytest.approx(rpm, rel=1e-9)


def test_zero_mass_gives_zero_velocity_not_nan():
    v = ha.hover_velocity(0.0, RADIUS)
    assert v == 0.0 and math.isfinite(v)


@settings(max_examples=100, deadline=None)
@given(pack=st.floats(500, 5000))
def test_endurance_scales_linearly_with_capacity(pack):
    e = ha.hover_endurance_min(pack_mah=pack)
    base = ha.hover_endurance_min(pack_mah=1000)
    assert e == pytest.approx(base * pack / 1000, rel=1e-9)
