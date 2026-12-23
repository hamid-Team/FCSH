"""Tests for code/proximity_effect.py -- the near-surface thrust model.

The model predicts more thrust close to a surface, and the flight controller
never reports it. These tests pin the closed form, the domain of validity, and
the refusal behaviour, so a wrong number cannot pass silently. They complement
scripts/check_proximity.py, which sweeps the same properties as a gate.
"""

import math
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "code"))

import proximity_effect as pe  # noqa: E402

R = pe.ROTOR_RADIUS_M


def test_radius_matches_the_8x4_propeller():
    # 8x4 in: 4 in radius
    assert pytest.approx(4 * 0.0254) == R


def test_eta_is_unity_far_from_any_surface():
    assert pe.eta_ground_effect(100 * R, R).eta == pytest.approx(1.0, abs=1e-4)


def test_known_closed_form_values():
    # eta = 1 / (1 - (R/4z)^2)
    assert pe.eta_ground_effect(1 * R, R).eta == pytest.approx(16 / 15)
    assert pe.eta_ground_effect(2 * R, R).eta == pytest.approx(16 / 15.75)


def test_thrust_increases_towards_the_ground():
    near = pe.eta_ground_effect(0.6 * R, R).eta
    far = pe.eta_ground_effect(3.0 * R, R).eta
    assert near > far > 1.0


def test_invalid_heights_return_nan_not_a_number():
    for ratio in (0.1, 0.2, 0.3, 0.49):
        p = pe.eta_ground_effect(ratio * R, R)
        assert not p.valid
        assert math.isnan(p.eta)
        assert p.note


def test_the_boundary_answers():
    p = pe.eta_ground_effect(pe.MIN_VALID_Z_OVER_R * R, R)
    assert p.valid and math.isfinite(p.eta)


def test_negative_height_is_rejected():
    with pytest.raises(ValueError):
        pe.eta_ground_effect(-1.0, R)


def test_zero_radius_is_rejected():
    with pytest.raises(ValueError):
        pe.eta_ground_effect(0.1, 0.0)


def test_bench_heights_are_the_planned_ones():
    assert pe.BENCH_HEIGHTS_OVER_R == (0.5, 1.0, 2.0, 4.0)


def test_prediction_lies_inside_the_documented_acceptance_bands():
    """docs/GROUND_EFFECT_BENCH.md promises these bands; the model must sit in them."""
    for ratio, (lo, hi) in pe.ACCEPTANCE_BANDS.items():
        pred = pe.eta_ground_effect(ratio * R, R).eta
        assert lo <= pred <= hi, f"z/R={ratio}: {pred:.3f} outside [{lo}, {hi}]"


def test_the_bands_are_asymmetric_where_the_model_over_predicts():
    lo, hi = pe.ACCEPTANCE_BANDS[0.5]
    assert hi - 1.0 > 1.0 - lo, "0.5R band should be wider above the prediction"


def test_thrust_helper_scales_and_refuses():
    assert pe.expected_thrust_n(10.0, 1.0 * R, R) == pytest.approx(10.0 * 16 / 15)
    assert math.isnan(pe.expected_thrust_n(10.0, 0.2 * R, R))
