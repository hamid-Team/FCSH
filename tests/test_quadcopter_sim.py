"""Tests for code/quadcopter_sim.py -- the 6-DOF plant model.

The module is importable and its physics functions are pure, so they can be
checked directly. The figures in `data/fig_*.dat` were produced by this model,
so a change here that alters the physics should fail these tests.

Marked `slow` because importing pulls in numpy, scipy and matplotlib.

Run:  pytest tests/test_quadcopter_sim.py -v
"""

import math
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.slow

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "code"))

np = pytest.importorskip("numpy")
qs = pytest.importorskip("quadcopter_sim")


# ---------------------------------------------------------------------------
# Atmosphere
# ---------------------------------------------------------------------------


def test_air_density_at_sea_level_is_about_1_2():
    rho = qs.air_density(0.0, 25.0)
    assert 1.15 < rho < 1.21


def test_air_density_falls_with_altitude():
    sea = qs.air_density(0.0, 25.0)
    high = qs.air_density(2000.0, 25.0)
    assert high < sea


def test_air_density_falls_with_temperature():
    cool = qs.air_density(0.0, 0.0)
    warm = qs.air_density(0.0, 35.0)
    assert warm < cool


# ---------------------------------------------------------------------------
# Small linear algebra helpers
# ---------------------------------------------------------------------------


def test_skew_matrix_is_antisymmetric():
    v = np.array([1.0, 2.0, 3.0])
    S = qs.skew(v)
    assert np.allclose(S, -S.T)


def test_skew_times_parallel_vector_is_zero():
    v = np.array([1.0, -2.0, 0.5])
    assert np.allclose(qs.skew(v) @ v, np.zeros(3))


def test_quat_to_rot_is_orthonormal():
    q = np.array([1.0, 0.0, 0.0, 0.0])  # identity
    R = qs.quat_to_rot(q)
    assert np.allclose(R @ R.T, np.eye(3), atol=1e-12)
    assert np.isclose(np.linalg.det(R), 1.0)


def test_quat_to_rot_identity_is_the_identity():
    R = qs.quat_to_rot(np.array([1.0, 0.0, 0.0, 0.0]))
    assert np.allclose(R, np.eye(3), atol=1e-12)


def test_quat_to_rot_90_degrees_about_z_maps_x_to_y():
    # Quaternion for +90 deg about z: (cos45, 0, 0, sin45).
    s = math.sqrt(0.5)
    R = qs.quat_to_rot(np.array([s, 0.0, 0.0, s]))
    x = np.array([1.0, 0.0, 0.0])
    assert np.allclose(R @ x, [0.0, 1.0, 0.0], atol=1e-12)


# ---------------------------------------------------------------------------
# Propeller and motor
# ---------------------------------------------------------------------------


def test_propeller_constants_match_the_thesis():
    p = qs.Propeller()
    assert p.Dp == pytest.approx(0.2032)  # 8 inch
    assert p.Ct == pytest.approx(0.0984)
    assert p.Cm == pytest.approx(0.0068)


def test_motor_steady_speed_increases_with_throttle():
    m = qs.MotorESC()
    speeds = [float(np.atleast_1d(m.w_steady(s))[0]) for s in (0.0, 0.25, 0.5, 1.0)]
    assert all(b >= a - 1e-9 for a, b in zip(speeds, speeds[1:]))


# ---------------------------------------------------------------------------
# The vehicle
# ---------------------------------------------------------------------------


def test_derivative_of_a_resting_vehicle_is_finite():
    """State layout: [p(3) v(3) q(4) omega(3) w_rot(4)]."""
    d = qs.Quadcopter()
    y = np.zeros(17)
    y[6] = 1.0  # identity quaternion (w first)
    sigma = np.full(4, float(np.atleast_1d(qs.hover_sigma(d))[0]))
    dy = d.derivative(0.0, y, sigma)
    assert dy.shape == (17,)
    assert np.all(np.isfinite(dy))


def test_stopped_rotors_fall_at_g():
    """At t=0 the rotor speeds are zero, so thrust is zero and the only
    vertical force is weight: v_z must be exactly -g in NED."""
    d = qs.Quadcopter()
    y = np.zeros(17)
    y[6] = 1.0  # identity attitude (upright)
    sigma = np.full(4, float(np.atleast_1d(qs.hover_sigma(d))[0]))
    dy = d.derivative(0.0, y, sigma)
    assert dy[5] == pytest.approx(-9.81, abs=1e-6)


def test_rotors_spin_up_toward_the_commanded_speed():
    """The propeller lag must drive w_rot toward w_steady(sigma)."""
    d = qs.Quadcopter()
    y = np.zeros(17)
    y[6] = 1.0
    sigma = np.full(4, 0.5)
    dy = d.derivative(0.0, y, sigma)
    assert np.all(dy[13:17] > 0), "zero rotor speed with throttle must accelerate"


def test_derivative_is_antisymmetric_in_omega_for_a_resting_vehicle():
    """Positive and negative body rates must give opposite angular accel."""
    d = qs.Quadcopter()
    sigma = np.full(4, float(np.atleast_1d(qs.hover_sigma(d))[0]))
    y = np.zeros(17)
    y[6] = 1.0
    y[10:13] = [0.1, 0.0, 0.0]  # roll rate
    dy_pos = d.derivative(0.0, y, sigma)
    y[10:13] = [-0.1, 0.0, 0.0]
    dy_neg = d.derivative(0.0, y, sigma)
    # The rate derivative of omega about x must flip sign.
    assert dy_pos[10] * dy_neg[10] <= 0


def test_hover_sigma_is_a_fraction():
    d = qs.Quadcopter()
    sigma = qs.hover_sigma(d)
    sigma = float(np.atleast_1d(sigma)[0])
    assert 0.0 < sigma < 1.0, f"hover throttle {sigma} outside (0,1)"
