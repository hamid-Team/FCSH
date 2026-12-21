"""Tests for the Deep-dive panel's display and safety fixes.

Each test pins a defect that was visible in a real screenshot of the panel:
an absent interface reported as "rx 0 B tx 0 B", a route line computed on the
wrong host, a GPS fix that was always 0, and an unexplained UNAVAILABLE.
The fix-count test is the important one: a setpoint on an unfixed position is
a safety defect, not a cosmetic one.
"""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

QtWidgets = pytest.importorskip("PyQt5.QtWidgets")
pytest.importorskip("PyQt5.QtCore")

import gcs_deepdive as dd  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


class FakeMaster:
    def __init__(self):
        self.sent = []
        outer = self

        class Mav:
            @staticmethod
            def set_position_target_global_int_send(*a):
                outer.sent.append(a)

        self.mav = Mav()
        self.target_system = 1
        self.target_component = 1


def panel(app):
    w = dd.DeepDiveTab()
    w._sample_rtt = lambda snap: None  # no ssh in tests
    w._pos = {"lat": 45.2460896, "lon": -75.7408413, "alt": 108.8}
    w._master = FakeMaster()
    return w


def test_fix_below_three_blocks_the_setpoint(app):
    w = panel(app)
    w.set_fix(2)
    assert "BLOCKED" in w.sp_label.text()
    w.do_send_setpoint()
    assert w._master.sent == []  # nothing was sent
    assert "fix 2" in w.cmd_log.toPlainText()


def test_fix_zero_is_never_reported_as_ready(app):
    """The screenshot showed '(fix 0)' next to 'held at', which reads as ready."""
    w = panel(app)
    w.set_fix(0)
    text = w.sp_label.text()
    assert "(fix 0)" not in text
    assert "BLOCKED" in text


def test_fix_three_labels_ready_and_sends(app):
    w = panel(app)
    w.set_fix(3)
    assert "ready" in w.sp_label.text()
    w.guard.add_sample(30.0)
    w.guard.add_sample(31.0)
    w.guard.add_sample(32.0)
    w.do_send_setpoint()
    assert len(w._master.sent) == 1


def test_no_position_yet_is_stated(app):
    w = panel(app)
    w._pos = {}
    w.set_fix(3)
    assert "waiting for a GPS position" in w.sp_label.text()


def test_absent_ppp0_is_not_reported_as_zero_bytes(app):
    """Defect: 'ppp0 address - rx 0 B tx 0 B' read as a working idle link."""
    w = panel(app)
    snap = {
        "state": "NO_PATH",
        "why": "ppp0 absent",
        "ppp": {"present": False, "addressed": False, "rx": 0, "tx": 0},
        "wifi": {"name": "wlan0", "addressed": False},
        "route": {"text": ""},
    }
    text = w._lte_lines(snap, {}, "")
    joined = "\n".join(text)
    assert "rx 0 B" not in joined
    assert "UNAVAILABLE: interface absent" in joined


def test_security_table_fills_after_a_download_and_reports_it(app):
    """The table was empty in normal use: nothing ever gave it parameters."""
    w = panel(app)
    w.set_params({"FS_THR_ENABLE": 0, "FENCE_ENABLE": 1, "ARMING_CHECK": 1})
    assert w.sec_table.rowCount() == 7  # every listed parameter, absent ones say so
    assert "assessed from 3 parameters" in w.sec_note.text()


def test_deep_dive_can_ask_for_a_parameter_download(app, monkeypatch):
    w = panel(app)

    class Worker:
        asked = 0

        def fetch_params(self):
            Worker.asked += 1

    class Win:
        worker = Worker()

    monkeypatch.setattr(w, "window", lambda: Win())
    w.request_params()
    assert Worker.asked == 1


def test_null_parameter_does_not_crash_the_security_table(app):
    """A real aircraft returned a null parameter and the table raised TypeError."""
    w = panel(app)
    w.set_params({"FS_THR_ENABLE": 0, "GCS_FENCE_ENABLE": None, "ARMING_CHECK": 1})
    assert w.sec_table.rowCount() > 0
    texts = [w.sec_table.item(r, 2).text() for r in range(w.sec_table.rowCount())]
    assert any("UNAVAILABLE" in t for t in texts)


def test_loopback_route_is_never_reported_as_the_aircraft_route(app):
    """Defect: the ground station's own 'dev lo' line appeared as the route."""
    w = panel(app)
    snap = {
        "state": "HEALTHY",
        "why": "ok",
        "ppp": {"present": True, "addressed": True, "ip": "10.0.0.2", "rx": 1, "tx": 2},
        "wifi": {"name": "wlan0", "addressed": True, "ip": "192.168.1.2"},
        "route": {"text": "local 10.173.249.142 dev lo src 10.173.249.142"},
    }
    joined = "\n".join(w._lte_lines(snap, {}, ""))
    assert "dev lo" not in joined
    assert "UNAVAILABLE" in joined


def test_pi_route_is_labeled_as_the_aircraft_view(app):
    w = panel(app)
    snap = {
        "state": "HEALTHY",
        "why": "ok",
        "ppp": {"present": True, "addressed": True, "ip": "10.0.0.2", "rx": 1, "tx": 2},
        "wifi": {"name": "wlan0", "addressed": True, "ip": "192.168.1.2"},
        "route": {"text": "10.173.249.142 dev ztxoodryfo src 10.173.249.212"},
    }
    joined = "\n".join(w._lte_lines(snap, {}, ""))
    assert "route from aircraft to ground host: 10.173.249.142 dev ztxoodryfo" in joined


def test_route_line_names_the_ground_host_and_says_when_unknown(app):
    w = panel(app)
    snap = {
        "state": "HEALTHY",
        "why": "ok",
        "ppp": {"present": True, "addressed": True, "ip": "10.0.0.2", "rx": 1, "tx": 2},
        "wifi": {"name": "wlan0", "addressed": True, "ip": "192.168.1.2"},
        "route": {"text": ""},
    }
    joined = "\n".join(w._lte_lines(snap, {}, ""))
    assert "route from aircraft: UNAVAILABLE" in joined


def test_recorded_cell_is_labelled_with_its_age(app):
    """PPP owns the UART, so radio state is captured at dial and must show its age."""
    w = panel(app)
    snap = {"state": "HEALTHY", "why": "ok", "ppp": {}, "wifi": {}, "route": {}}
    cell = {
        "band": "20",
        "cell_id": "1A2B3C4D",
        "pcid": "123",
        "rsrp": "-92",
        "rsrq": "-11",
        "_age_s": 42.0,
    }
    joined = "\n".join(w._lte_lines(snap, cell, ""))
    assert "recorded 42 s ago" in joined
    assert "RSRP -92 dBm" in joined


def test_cell_unavailable_carries_its_reason(app):
    w = panel(app)
    snap = {"state": "HEALTHY", "why": "ok", "ppp": {}, "wifi": {}, "route": {}}
    joined = "\n".join(w._lte_lines(snap, {}, "no serving-cell reply"))
    assert "serving cell: UNAVAILABLE (no serving-cell reply)" in joined
