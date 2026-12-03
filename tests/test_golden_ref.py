"""Tests for code/golden_ref.py -- the three adaptation laws.

The thesis's central control claim is that the legacy law is a one-way ratchet
and the regressor law points the other way. These tests assert exactly that,
on the two cases the module's own docstring sets up, plus the invariants the
laws must satisfy.

Run:  pytest tests/test_golden_ref.py -v
"""

import math
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "code"))

import golden_ref as gr  # noqa: E402


# ---------------------------------------------------------------------------
# Constants fixed by the ArduCopter reference
# ---------------------------------------------------------------------------


def test_constants_match_the_reference_implementation():
    assert gr.AM == pytest.approx(166.6)
    assert gr.BM == gr.AM
    assert gr.MAX_THETA == 5.0


def test_three_laws_are_declared():
    assert set(gr.LAWS) == {"legacy", "regressor", "regressor-leak"}


def test_every_law_has_a_step_function():
    for law in gr.LAWS:
        assert law in gr.STEP, f"{law} has no step function registered"


# ---------------------------------------------------------------------------
# The clamp
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "value,expected",
    [
        (0.0, 0.0),
        (4.9, 4.9),
        (-4.9, -4.9),
        (5.0, 5.0),
        (-5.0, -5.0),
        (5.1, 5.0),
        (-5.1, -5.0),
        (1e9, 5.0),
        (-1e9, -5.0),
    ],
)
def test_clamp_holds_theta_at_the_symmetric_limit(value, expected):
    assert gr.clamp(value) == expected


# ---------------------------------------------------------------------------
# The reference model
# ---------------------------------------------------------------------------


def test_reference_model_is_stable_and_monotone():
    xm = 0.0
    seen = []
    for _ in range(400):
        xm = gr.update_reference_model(xm, 1.0, 1.0 / 400.0)
        seen.append(xm)
    # First-order lag toward cmd/AM scaled: rises, never overshoots badly.
    assert all(b >= a - 1e-12 for a, b in zip(seen, seen[1:]))
    assert seen[-1] > 0


def test_reference_model_decays_to_zero_without_command():
    xm = 1.0
    for _ in range(2000):
        xm = gr.update_reference_model(xm, 0.0, 1.0 / 400.0)
    assert abs(xm) < 1e-6


# ---------------------------------------------------------------------------
# The ratchet: the claim the thesis makes
# ---------------------------------------------------------------------------


def test_case1_legacy_ratchets_one_way():
    """Case 1 of the module's own docstring.

    The aircraft is stationary (zero command) but rolling at 3 Hz -- a
    disturbance. The legacy law integrates -gamma*r^2*dt and runs one way;
    the regressor law's update cancels and stays at zero.
    """
    dt = 1.0 / 400.0
    n = int(10.0 / dt)
    cmd = [0.0] * n
    rate = [0.02 * math.sin(2 * math.pi * 3.0 * i * dt) for i in range(n)]

    legacy, _ = gr.run_law("legacy", cmd, rate, dt)
    regressor, _ = gr.run_law("regressor", cmd, rate, dt)

    # The legacy law moves, and only in one direction.
    assert max(legacy) - min(legacy) > 1e-3
    assert all(b <= a + 1e-12 for a, b in zip(legacy, legacy[1:]))
    # The regressor law does not move at all on this case.
    assert max(regressor) == min(regressor) == 0.0


def test_regressor_and_legacy_move_in_opposite_directions():
    """The two laws push theta_x to opposite rails on the same data."""
    n = 4000
    cmd = [0.6 * math.sin(2 * math.pi * 4.0 * i / 400.0) for i in range(n)]
    rate = [0.0] * n  # plant does not follow
    legacy, _ = gr.run_law("legacy", cmd, rate, 1.0 / 400.0)
    regressor, _ = gr.run_law("regressor", cmd, rate, 1.0 / 400.0)
    assert legacy[-1] * regressor[-1] <= 0, "the two laws must not ratchet in the same direction"


def test_theta_never_leaves_the_clamp_in_any_law():
    n = 4000
    cmd = [2.0 * math.sin(2 * math.pi * 5.0 * i / 400.0) for i in range(n)]
    rate = [0.0] * n
    for law in gr.LAWS:
        out, _ = gr.run_law(law, cmd, rate, 1.0 / 400.0)
        assert all(abs(v) <= gr.LIMIT + 1e-9 for v in out), f"{law} left the clamp"


def test_output_length_matches_input_length():
    cmd = [0.1] * 50
    rate = [0.0] * 50
    for law in gr.LAWS:
        out, err = gr.run_law(law, cmd, rate, 1.0 / 400.0)
        assert len(out) == 50 and len(err) == 50


def test_leak_law_decays_more_than_plain_regressor():
    """sigma > 0 must pull theta back toward zero."""
    n = 2000
    cmd = [0.6] * n
    rate = [0.0] * n
    plain, _ = gr.run_law("regressor", cmd, rate, 1.0 / 400.0, sigma=1.0)
    leak, _ = gr.run_law("regressor-leak", cmd, rate, 1.0 / 400.0, sigma=5.0)
    assert abs(leak[-1]) <= abs(plain[-1]) + 1e-9


def test_step_is_a_pure_function_of_its_arguments():
    """Calling a step twice with the same inputs must give the same result."""
    for law in gr.LAWS:
        step = gr.STEP[law]
        a = (
            step(0.1, 0.2, 10.0, 0.3, 0.25, 1.0 / 400.0, 1.0)
            if law == "regressor-leak"
            else step(0.1, 0.2, 10.0, 0.3, 0.25, 1.0 / 400.0)
        )
        b = (
            step(0.1, 0.2, 10.0, 0.3, 0.25, 1.0 / 400.0, 1.0)
            if law == "regressor-leak"
            else step(0.1, 0.2, 10.0, 0.3, 0.25, 1.0 / 400.0)
        )
        assert a[0] == b[0] and a[1] == b[1]
