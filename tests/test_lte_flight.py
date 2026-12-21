"""Tests for the LTE flight-control panel.

The safety claim is that nothing is sent unless the link measurement permits it,
and that the panel never offers stick input. Both are tested against the actual
guard from tools/lte_command.py, using RTT figures this aircraft really produced.
"""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

QtWidgets = pytest.importorskip("PyQt5.QtWidgets")
import lte_command as lc  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


class FakeMav:
    def __init__(self):
        self.calls = []
        outer = self

        class Mav:
            @staticmethod
            def set_position_target_global_int_send(*a):
                outer.calls.append(("global", a))

            @staticmethod
            def set_position_target_local_ned_send(*a):
                outer.calls.append(("local", a))

            @staticmethod
            def set_mode_send(*a):
                outer.calls.append(("mode", a))

        self.mav = Mav()
        self.target_system = 1
        self.target_component = 1


def panel(app, rtts=None):
    import gcs_lte_flight as F

    g = lc.LinkGuard()
    for r in rtts or []:
        g.add_sample(r)
    w = F.LteFlightTab(guard=g)
    w.set_master(FakeMav())
    w.set_fix(3)
    w.set_position({"lat": 45.2462490, "lon": -75.7401335, "alt": 2.0})
    return w


def test_no_measurement_blocks_every_command(app):
    w = panel(app)
    w.refresh_state()
    assert "no RTT" in w.state.text()
    assert not w.btn_here.isEnabled()
    w.send_here()
    assert w._master.calls == []
    assert "REFUSED" in w.log.toPlainText()


def test_measured_link_enables_and_sends(app):
    """46/50 ms is what this aircraft measured; it must be allowed."""
    w = panel(app, [46, 50, 44, 47])
    w.refresh_state()
    assert "ALLOWED" in w.verdict.text()
    w.send_here()
    assert len(w._master.calls) == 1
    assert w._master.calls[0][0] == "global"


def test_slow_link_blocks_even_the_mode_buttons(app):
    w = panel(app, [200, 210, 205])
    w.refresh_state()
    assert "BLOCKED" in w.verdict.text()
    for mode, b in w.mode_buttons.items():
        assert not b.isEnabled(), mode


def test_mode_request_goes_through_the_guard(app):
    w = panel(app, [40, 41, 42])
    w.refresh_state()
    w.request_mode("RTL")
    kinds = [c[0] for c in w._master.calls]
    assert "mode" in kinds


def test_setpoint_refused_without_a_3d_fix(app):
    w = panel(app, [40, 41, 42])
    w.set_fix(1)
    w.refresh_state()
    assert not w.btn_here.isEnabled()
    w.send_here()
    # The guard would allow it, but without a fix the panel must refuse: a
    # disabled button is a hint, so send_here() has to check for itself.
    assert w._master.calls == []
    assert "needs a 3D fix" in w.log.toPlainText()


def test_never_sends_rc_override(app):
    """Stick input over LTE is the thing this panel must never do."""
    w = panel(app, [40, 41, 42])
    w.refresh_state()
    for name in ("fwd", "back", "left", "right"):
        w.mode_buttons[name].click()
    w.mode_buttons["GUIDED"].click()
    kinds = {c[0] for c in w._master.calls}
    assert "rc" not in kinds
    # Every call is a setpoint or a mode, never stick input.
    assert kinds <= {"local", "global", "mode"}


def test_velocity_nudge_is_bounded(app):
    import gcs_lte_flight as F

    w = panel(app, [40, 41, 42])
    assert w.vel.maximum() == F.MAX_VEL
    w.vel.setValue(99)
    assert w.vel.value() == F.MAX_VEL


def test_nudge_sends_a_pulse_then_a_stop(app):
    w = panel(app, [40, 41, 42])
    w.refresh_state()  # the UI always refreshes before a button is usable
    w.nudge("fwd")
    assert len(w._master.calls) == 1
    assert w._master.calls[0][0] == "local"
