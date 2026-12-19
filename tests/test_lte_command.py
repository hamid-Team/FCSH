"""Tests for tools/lte_command.py -- the LTE setpoint guard.

The guard is the safety argument of the LTE command channel, so it is tested
for the thing that matters: **it must refuse**, not merely accept in the happy
case. Every test below that asserts a refusal is a test against a link this
aircraft actually measured (34.7 ms typical, far worse at the tail).
"""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import lte_command as lc  # noqa: E402


def guarded(samples):
    g = lc.LinkGuard()
    for s in samples:
        g.add_sample(s)
    return g


def test_refuses_with_no_measurement():
    """An unmeasured link must never be commanded."""
    allowed, reason = lc.LinkGuard().check("setpoint")
    assert allowed is False
    assert "no RTT" in reason


def test_refuses_with_too_few_samples():
    allowed, reason = guarded([40.0, 41.0]).check("setpoint")
    assert allowed is False
    assert "at least 3" in reason


def test_allows_a_link_measured_within_limits():
    g = guarded([34.0, 35.0, 36.0])
    allowed, reason = g.check("setpoint")
    assert allowed is True
    assert "RTT mean" in reason


def test_refuses_when_mean_exceeds_the_ceiling():
    """A 200 ms link cannot carry setpoints even if every sample 'arrives'."""
    g = guarded([200.0, 210.0, 205.0])
    allowed, reason = g.check("setpoint")
    assert allowed is False
    assert "exceeds" in reason


def test_refuses_on_a_latency_spike_even_with_a_good_mean():
    """The tail matters more than the mean: one stale send is still stale."""
    g = guarded([30.0, 31.0, 320.0])
    allowed, reason = g.check("setpoint")
    assert allowed is False
    assert "worst RTT" in reason


def test_refuses_unknown_actions():
    g = guarded([30.0, 31.0, 32.0])
    allowed, reason = g.check("arm")
    assert allowed is False
    assert "not permitted" in reason


def test_send_raises_and_does_not_call_the_sender_when_refused():
    called = []
    g = guarded([400.0, 400.0, 400.0])
    with pytest.raises(lc.SendRefused):
        g.send("setpoint", lambda: called.append("sent"))
    assert called == []
    assert g.history[-1]["verdict"] == "REFUSED"


def test_send_calls_the_sender_when_allowed():
    called = []
    g = guarded([30.0, 30.0, 30.0])
    g.send("setpoint", lambda: called.append("sent"))
    assert called == ["sent"]
    assert g.history[-1]["verdict"] == "SENT"


def test_a_sent_command_records_the_rtt_it_was_judged_on():
    """The latency must be tied to the individual message, not a summary."""
    g = guarded([30.0, 32.0, 34.0])
    g.send("setpoint", lambda: None)
    rec = g.history[-1]
    assert rec["verdict"] == "SENT"
    assert rec["rtt_ms"] == pytest.approx(32.0)
    assert "send returned in" in rec["detail"]
    assert rec["t"]


def test_a_refused_command_records_the_rtt_too():
    g = guarded([400.0, 400.0, 400.0])
    with pytest.raises(lc.SendRefused):
        g.send("setpoint", lambda: None)
    rec = g.history[-1]
    assert rec["verdict"] == "REFUSED"
    assert rec["rtt_ms"] == pytest.approx(400.0)


def test_jitter_is_reported():
    g = guarded([30.0, 40.0, 30.0])
    st = g.rtt_stats()
    assert st["min"] == 30.0
    assert st["max"] == 40.0
    assert st["jitter"] == pytest.approx(10.0)


def test_only_safe_modes_are_permitted():
    assert lc.mode_id("GUIDED") == 4
    assert lc.mode_id("RTL") == 6
    assert lc.mode_id("LAND") == 9
    for bad in ("STABILIZE", "ACRO", "MANUAL"):
        with pytest.raises(lc.SendRefused):
            lc.mode_id(bad)


def test_setpoint_refuses_non_finite_values():
    class M:
        class mav:
            @staticmethod
            def set_position_target_global_int_send(*a):
                raise AssertionError("must not be called")

        target_system = 1
        target_component = 1

    with pytest.raises(lc.SendRefused):
        lc.send_setpoint(M(), float("nan"), 0.0, 10.0)


def test_setpoint_refuses_out_of_range_coordinates():
    class M:
        class mav:
            @staticmethod
            def set_position_target_global_int_send(*a):
                raise AssertionError("must not be called")

        target_system = 1
        target_component = 1

    with pytest.raises(lc.SendRefused):
        lc.send_setpoint(M(), 91.0, 0.0, 10.0)


def test_setpoint_sends_position_only_with_relative_altitude():
    sent = {}

    class M:
        class mav:
            @staticmethod
            def set_position_target_global_int_send(*a):
                sent["args"] = a

        target_system = 1
        target_component = 1

    lc.send_setpoint(M(), 36.75, 3.05, 12.0)
    args = sent["args"]
    # frame, type_mask, lat, lon, alt
    assert args[3] == lc.MAV_FRAME_GLOBAL_RELATIVE_ALT_INT
    assert args[4] == lc.POSITION_ONLY
    assert args[5] == int(36.75 * 1e7)
    assert args[7] == 12.0
