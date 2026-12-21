"""Tests for the LTE parameter policy and editor.

The safety claim of this feature is narrow and testable:

* a write is **refused** for families that can make the aircraft unflyable;
* a write is **not reported as done** unless the aircraft echoes the value --
  because this firmware silently ignores a REAL32 PARAM_SET, so "sent" is not
  evidence.

Every refusal test here corresponds to a real parameter on this airframe.
"""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import param_policy as P  # noqa: E402


# --------------------------------------------------------------- policy
@pytest.mark.parametrize(
    "name",
    [
        "FS_THR_ENABLE",
        "FENCE_RADIUS",
        "RTL_ALT",
        "LAND_SPEED",
        "WPNAV_SPEED",
        "ATC_RAT_RLL_P",
        "MOT_THST_HOVER",
        "BATT_LOW_VOLT",
    ],
)
def test_safe_families_are_writable(name):
    allowed, why = P.family_reason(name)
    assert allowed, why


@pytest.mark.parametrize(
    "name",
    [
        "SERVO2_FUNCTION",
        "FRAME_TYPE",
        "INS_ACC_ID",
        "SERIAL5_BAUD",
        "AHRS_ORIENTATION",
        "MOT_PWM_MIN",
        "BATT_VOLT_MULT",
        "EK2_IMU_MASK",
        "COMPASS_USE2",
        "RC3_MIN",
    ],
)
def test_dangerous_families_are_refused(name):
    """These are the parameters where a remote mistake is unrecoverable."""
    allowed, why = P.family_reason(name)
    assert not allowed
    assert why.startswith("refused")


def test_unknown_family_is_read_only():
    allowed, why = P.family_reason("SOMETHING_ELSE_1")
    assert not allowed
    assert "read-only over LTE" in why


def test_forbidden_wins_over_a_writable_prefix():
    """MOT_THST_ is writable but MOT_PWM_ must not be, and both start MOT_."""
    assert P.family_reason("MOT_THST_HOVER")[0] is True
    assert P.family_reason("MOT_PWM_MIN")[0] is False


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), "abc", None])
def test_non_numeric_values_are_refused(bad):
    with pytest.raises(P.WriteRefused):
        P.check_value("RTL_ALT", bad)


# --------------------------------------------------------------- read-back
def test_a_write_that_does_not_take_effect_is_refused():
    """The REAL32-silently-ignored case: set() succeeds, nothing changes."""
    sent = []

    def set_fn(name, value):
        sent.append(value)  # accepted and dropped, as this firmware does

    def read_fn(name):
        return 100.0  # the old value, forever

    with pytest.raises(P.WriteRefused) as e:
        P.write_verified("RTL_ALT", 1500.0, set_fn, read_fn)
    assert "did not take effect" in str(e.value)
    assert len(sent) == 3  # it retried, then gave up


def test_a_write_that_takes_effect_returns_the_read_value():
    state = {"v": 1000.0}

    def set_fn(name, value):
        state["v"] = value

    def read_fn(name):
        return state["v"]

    assert P.write_verified("RTL_ALT", 1500.0, set_fn, read_fn) == 1500.0


def test_read_back_tolerates_float_rounding():
    def set_fn(name, value):
        pass

    def read_fn(name):
        return 1500.2  # REAL32 storage of 1500.0

    assert P.write_verified("RTL_ALT", 1500.0, set_fn, read_fn, tolerance=0.5) == 1500.2


def test_no_reply_at_all_is_a_refusal_not_a_success():
    def set_fn(name, value):
        pass

    def read_fn(name):
        return None

    with pytest.raises(P.WriteRefused):
        P.write_verified("RTL_ALT", 1500.0, set_fn, read_fn)


def test_policy_stops_a_forbidden_write_before_sending_anything():
    called = []

    with pytest.raises(P.WriteRefused):
        P.write_verified(
            "SERVO1_FUNCTION", 34, set_fn=lambda n, v: called.append(n), read_fn=lambda n: 34
        )
    assert called == []


# --------------------------------------------------------------- editor
QtWidgets = pytest.importorskip("PyQt5.QtWidgets")


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def editor(app):
    import gcs_lte_control as C

    w = C.LteControlTab()
    w.set_master(object())  # only non-None is checked before policy
    return w


def test_editor_marks_writable_and_read_only_rows(app):
    w = editor(app)
    w.set_params({"FS_THR_ENABLE": 0, "SERVO1_FUNCTION": 33, "RTL_ALT": 1500})
    texts = {}
    for r in range(w.table.rowCount()):
        texts[w.table.item(r, 0).text()] = w.table.item(r, 2).text()
    assert texts["FS_THR_ENABLE"] == "yes"
    assert texts["RTL_ALT"] == "yes"
    assert texts["SERVO1_FUNCTION"] == "read-only"


def test_editor_reports_counts_from_the_download(app):
    w = editor(app)
    w.set_params({"FS_THR_ENABLE": 0, "SERVO1_FUNCTION": 33, "RTL_ALT": 1500})
    assert "3 parameters read" in w.status.text()
    assert "2 writable" in w.status.text()


def test_filter_typed_before_a_download_still_shows_rows(app):
    """A filter entered before pressing Read hid every row: it looked failed."""
    w = editor(app)
    w.search.setText("FENCE")
    w.set_params({"FENCE_ENABLE": 1, "FENCE_RADIUS": 300, "SERIAL5_BAUD": 921})
    visible = [
        w.table.item(r, 0).text() for r in range(w.table.rowCount()) if not w.table.isRowHidden(r)
    ]
    assert visible == ["FENCE_ENABLE", "FENCE_RADIUS"]


def test_mode_request_without_a_guard_is_refused(app):
    w = editor(app)
    w.guard = None
    w.request_mode()
    assert "no guard" in w.rtt_lbl.text()
