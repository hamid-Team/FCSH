"""Tests for code/attitude_gate.py -- the pre-arm attitude check.

The gate exists because three flight logs show a level airframe with an inverted
attitude estimate, and the pre-arm check does not look at the estimate. These
tests pin the threshold against the real values from those logs, so the gate
cannot drift into accepting the condition that flipped the aircraft.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "code"))

import attitude_gate as ag  # noqa: E402


def test_a_level_airframe_passes():
    ok, msg = ag.verdict(0.3, 2.6)
    assert ok, msg
    assert ag.classify(ok) == "PROCEED"


def test_the_three_recorded_failures_would_be_refused():
    """The actual estimates that preceded three flips.

    Roll and pitch are taken from the logs; each pair produced a full-authority
    correction command and a flip within two seconds.
    """
    cases = [
        (21.4, 135.8),  # 00000009
        (13.3, 180.8),  # 00000013
        (1.3, 144.7),  # 00000015
    ]
    for roll, pitch in cases:
        ok, msg = ag.verdict(roll, pitch)
        assert not ok, f"({roll}, {pitch}) was accepted: {msg}"
        assert ag.classify(ok) == "DO NOT ARM"


def test_the_table_in_the_readme_matches_this_module():
    """data/flip_logs/README.md quotes the same numbers; they must not drift."""
    readme = ROOT / "data" / "flip_logs" / "README.md"
    if not readme.exists():
        pytest.skip("no flip-log extract present")
    text = readme.read_text()
    for log, (accel_tilt, estimate) in ag.FAILED_LOGS.items():
        assert log in text, f"{log} missing from the README"
        assert f"{estimate:.1f}" in text, (
            f"{log}: estimate {estimate} quoted in this module is not in the README"
        )


def test_limit_is_inclusive_at_the_boundary():
    ok_at, _ = ag.verdict(0.0, 10.0, limit=10.0)
    ok_over, _ = ag.verdict(0.0, 10.1, limit=10.0)
    assert ok_at
    assert not ok_over


def test_tilt_is_the_quadrature_sum():
    assert ag.tilt_magnitude(3.0, 4.0) == pytest.approx(5.0)
    assert ag.tilt_magnitude(0.0, 0.0) == 0.0


def test_a_large_single_axis_is_not_masked():
    """144 degrees of pitch with near-zero roll must fail: that is 00000015."""
    ok, _ = ag.verdict(1.3, 144.7)
    assert not ok


def test_cli_returns_nonzero_when_refused(monkeypatch):
    """The exit code is what a caller acts on, so it is asserted directly."""

    class FakeMsg:
        roll = 2.53  # ~145 deg
        pitch = -0.02

    class FakeConn:
        def wait_heartbeat(self, timeout=10):
            return object()

        def recv_match(self, type=None, blocking=True, timeout=2):
            return FakeMsg()

    import types

    fake_mavutil = types.SimpleNamespace(mavlink_connection=lambda *a, **k: FakeConn())
    monkeypatch.setitem(sys.modules, "pymavlink", types.SimpleNamespace(mavutil=fake_mavutil))
    monkeypatch.setitem(sys.modules, "pymavlink.mavutil", fake_mavutil)

    rc = ag.main(["--device", "/dev/null", "--samples", "1"])
    assert rc == 1


def test_settle_constants_come_from_measurement():
    """The settle window reflects how long the estimate actually takes.

    Measured 2026-12-30: convergence ranged from under 30 s to over 2 minutes
    after a 10 degree hand tilt. A 30 s window is therefore too short.
    """
    assert ag.SETTLE_SECONDS >= 120
    assert ag.SETTLE_BAND_DEG <= 2.0


def test_settled_requires_a_quiet_sequence():
    assert not ag.settled([-11.4, -8.0, -3.0]), "still converging, not settled"
    assert ag.settled([3.02, 3.03, 3.01]), "quiet readings are settled"
    assert not ag.settled([3.0]), "too few samples to call it settled"
