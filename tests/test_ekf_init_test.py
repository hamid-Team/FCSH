"""Tests for code/ekf_init_test.py -- the EKF2 vs EKF3 record.

The point of these tests is the discipline the record requires: a single boot is
not a population. The recorded failures were intermittent, so the module must
never let a clean single reading be written down as a fix.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "code"))

import ekf_init_test as ekf  # noqa: E402


def test_the_config_matches_what_the_aircraft_holds():
    """Read from the link 2026-12-29; the record must state the configuration."""
    assert ekf.CONFIG["AHRS_EKF_TYPE"] == 2
    assert ekf.CONFIG["EK3_ENABLE"] == 0


def test_the_three_failed_flights_are_recorded_with_both_numbers():
    assert len(ekf.FAILED) == 3
    for row in ekf.FAILED:
        assert row["accel_tilt"] < 2.0, "accel said level"
        assert row["estimate"] > 100.0, "estimate said inverted"
        assert row["estimate"] > ekf.LIMIT


def test_a_single_boot_is_never_recorded_as_conclusive():
    row = ekf.summary("EKF2", 3.4, boots=1)
    assert "not a population" in row["conclusion"]
    assert "not reproduced" in row["conclusion"]


def test_enough_boots_drops_the_caveat():
    row = ekf.summary("EKF2", 3.4, boots=5)
    assert "not a population" not in row["conclusion"]


def test_zero_boots_is_refused():
    with pytest.raises(ValueError):
        ekf.summary("EKF3", 2.0, boots=0)


def test_outcome_uses_the_same_limit_as_the_gate():
    assert ekf.outcome(3.4) == "PROCEED"
    assert ekf.outcome(10.0) == "PROCEED"
    assert ekf.outcome(144.7) == "DO NOT ARM"
    assert ekf.LIMIT == 10.0


def test_record_contains_both_estimators_when_compared():
    rec = ekf.build_record(3.4, 3, 2.1, 2)
    names = [r["estimator"] for r in rec["rows"]]
    assert names == ["EKF2", "EKF3"]
    assert rec["config_at_test"]["AHRS_EKF_TYPE"] == 2
    assert "not reproduced" in rec["note"]


def test_record_without_ekf3_has_only_the_baseline():
    rec = ekf.build_record(3.4, 1, None, 0)
    assert [r["estimator"] for r in rec["rows"]] == ["EKF2"]


def test_cli_writes_the_file(tmp_path):
    out = tmp_path / "rec.json"
    rc = ekf.main(["--compare", "3.4", "2", "2.1", "2", "--out", str(out)])
    assert rc == 0
    assert out.exists()
    assert "EKF3" in out.read_text()
