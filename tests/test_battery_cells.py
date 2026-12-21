"""The per-cell battery readout.

ArduCopter 3.6.12 reports NO cell count -- the full BATT_* parameter list was
read from the aircraft and contains none. The readout is therefore an operator
setting, and these tests pin that: the divisor comes from the selector, the
arithmetic is exact, and nothing claims the aircraft supplied it.
"""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

QtWidgets = pytest.importorskip("PyQt5.QtWidgets")


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def window(app, cells=3):
    import gcs_modern as G

    w = G.ModernGCS.__new__(G.ModernGCS)  # no thread, no connection
    QtWidgets.QMainWindow.__init__(w)
    G.ModernGCS._build(w)
    w.cell_count = cells
    w.cells_sel.setCurrentIndex(list((2, 3, 4, 6)).index(cells))
    return w


def feed(w, volt=11.27, batt=99):
    snap = {
        "volt": volt, "batt": batt, "rng": 0.0, "press": 0.0, "gspd": 0.0,
        "alt": 0.0, "fix": 3, "sats": 10, "thr": 0, "rc": [1500] * 8,
        "sv": [1000] * 4, "roll": 0.0, "pitch": 0.0, "yaw": 0.0, "climb": 0.0,
        "health": 0, "present": 0, "armed": False, "mode": "X",
    }
    import gcs_modern as G

    G.ModernGCS.on_update(w, snap)


def test_pack_voltage_and_cell_voltage_are_both_shown(app):
    w = window(app, 3)
    feed(w, 11.27, 99)
    assert w.g_batt.val.text() == "11.27 V"
    assert "3.76 V/cell" in w.g_batt.lbl.text()
    assert "99%" in w.g_batt.lbl.text()


def test_the_selector_changes_the_divisor(app):
    w = window(app, 2)
    feed(w, 11.27, 99)
    assert "5.63 V/cell" in w.g_batt.lbl.text()


@pytest.mark.parametrize("cells", [2, 3, 4, 6])
def test_arithmetic_is_exact(app, cells):
    w = window(app, cells)
    feed(w, 12.6, 100)
    expect = 12.6 / cells
    assert f"{expect:.2f}" in w.g_batt.lbl.text()


def test_the_tooltip_does_not_claim_the_aircraft_reported_it(app):
    w = window(app, 3)
    feed(w, 11.27, 99)
    tip = w.g_batt.lbl.toolTip().lower()
    assert "computed" in tip
    assert "operator" in tip or "estimate" in tip


def test_zero_volts_does_not_divide_by_zero(app):
    w = window(app, 3)
    feed(w, 0.0, 0)
    assert w.g_batt.val.text() == "--"
    assert "V/cell" not in w.g_batt.lbl.text()
