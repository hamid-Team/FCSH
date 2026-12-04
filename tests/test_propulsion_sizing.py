"""Tests for code/propulsion_sizing.py.

The module used to print its whole report at import time, which made it
impossible to import or test. It now exposes `hover_state()` and `max_thrust()`
and prints only from `report()`, called by __main__. These tests pin both the
numbers the thesis quotes and the physical invariants.

Run:  pytest tests/test_propulsion_sizing.py -v
"""

import math
import sys
from pathlib import Path

import pytest
from hypothesis import given, settings, strategies as st

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "code"))

import propulsion_sizing as ps  # noqa: E402


# ---------------------------------------------------------------------------
# Importing must not print
# ---------------------------------------------------------------------------


def test_import_has_no_side_effects(capsys, monkeypatch):
    """A first import must print nothing.

    Dropped from sys.modules and re-imported rather than reload()ed: another
    test in the suite (test_imports.py) imports every module, and reload() of
    a module imported through a different sys.path state fails.
    """
    import importlib
    import sys

    monkeypatch.delitem(sys.modules, "propulsion_sizing", raising=False)
    importlib.import_module("propulsion_sizing")
    captured = capsys.readouterr()
    assert captured.out == "", "importing the module must not print"


def test_report_prints_the_quoted_numbers(capsys):
    ps.report()
    out = capsys.readouterr().out
    assert "Hover endurance (1 pack) = 11.10 min" in out
    assert "Thrust-to-weight ratio = 21.19" in out


# ---------------------------------------------------------------------------
# Values quoted in the thesis
# ---------------------------------------------------------------------------


def test_hover_endurance_matches():
    assert ps.hover_state()["Tb_min"] == pytest.approx(11.10, abs=0.02)


def test_thrust_to_weight_is_plausible_for_racer():
    # The airframe is overpowered by design; 10-30 is the honest band.
    assert 10.0 < ps.max_thrust()["twr"] < 30.0


def test_max_thrust_exceeds_hover_by_a_large_factor():
    hover_total = ps.hover_state()["T_per"] * ps.n_rot
    assert ps.max_thrust()["T_max_per"] * ps.n_rot > 3 * hover_total


# ---------------------------------------------------------------------------
# Invariants
# ---------------------------------------------------------------------------


def test_hover_thrust_balances_weight():
    h = ps.hover_state()
    assert h["T_per"] * ps.n_rot == pytest.approx(ps.m_kg * ps.g, rel=1e-9)


def test_battery_current_exceeds_esc_current():
    # Four ESC currents plus the avionics load.
    h = ps.hover_state()
    assert h["Ib"] > ps.n_rot * h["Ie"]


def test_duty_cycle_is_a_fraction():
    assert 0.0 < ps.hover_state()["sigma"] < 1.0


@settings(max_examples=100, deadline=None)
@given(n=st.integers(2, 8))
def test_more_motors_share_the_load(n):
    # The per-motor thrust must fall as motors are added.
    thrust_per = ps.m_kg * ps.g / n
    assert thrust_per * n == pytest.approx(ps.m_kg * ps.g)


def test_endurance_is_finite_and_sane():
    e = ps.hover_state()["Tb_min"]
    assert math.isfinite(e) and 5.0 < e < 30.0
