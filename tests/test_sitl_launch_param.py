"""Tests for tools/sitl_launch_param.py -- the SITL launch overlay.

These assert the overlay does what the SITL session of 2026-12-28 found it must
do, and that it does NOT do the thing that broke the aircraft's other session:
carry a sensor or wiring fact that is true on the aircraft and false in the
simulator.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import sitl_launch_param as slp  # noqa: E402


def test_compass_selects_a_live_slot_not_slot_zero():
    """Slot 0 is SITL's dead magnetometer (RAW_IMU reports 0,0,0).

    Selecting it makes the EKF unable to solve yaw and the pre-arm check refuse
    with "Check mag field: 0". The overlay must turn it off.
    """
    body = slp.parse_parm(slp.overlay_text())
    assert body["COMPASS_USE"] == "0"
    assert body["COMPASS_USE2"] == "1"
    assert body["COMPASS_USE3"] == "1"


def test_servo_mapping_is_standard_x_not_the_aircraft_wiring():
    """The aircraft wires motors 1,4,2,3 to outputs 1..4.

    The stock SITL X airframe is 1,2,3,4. Carrying the aircraft order leaves the
    mixer and the physics disagreeing: level attitude, one motor high, its
    diagonal partner at idle. The overlay must restore the standard order.
    """
    body = slp.parse_parm(slp.overlay_text())
    assert body["SERVO1_FUNCTION"] == "33"
    assert body["SERVO2_FUNCTION"] == "34"
    assert body["SERVO3_FUNCTION"] == "35"
    assert body["SERVO4_FUNCTION"] == "36"
    # The aircraft's real order must not appear anywhere in the overlay.
    assert (body["SERVO2_FUNCTION"], body["SERVO3_FUNCTION"], body["SERVO4_FUNCTION"]) != (
        "36",
        "34",
        "35",
    )


def test_ground_contact_is_enabled():
    """SIM_GND_BEHAV=-1 leaves the plant free to fall through the ground."""
    body = slp.parse_parm(slp.overlay_text())
    assert body["SIM_GND_BEHAV"] == "1"


def test_frame_matches_the_x_physics_model():
    body = slp.parse_parm(slp.overlay_text())
    assert body["FRAME_CLASS"] == "1"
    assert body["FRAME_TYPE"] == "1"


def test_hover_throttle_is_not_forced_by_default():
    """Replacing the aircraft's 0.272 by default would hide the plant mismatch.

    MOT_THST_HOVER is a property of the aircraft (27% throttle); the simulator's
    plant has a different mass. Overriding it silently would make an overlay
    look like a correction of a wrong value.
    """
    body = slp.parse_parm(slp.overlay_text())
    assert "MOT_THST_HOVER" not in body


def test_hover_throttle_is_emitted_on_request():
    body = slp.parse_parm(slp.overlay_text(keep_hover_throttle=True))
    assert body["MOT_THST_HOVER"] == "0.5"


def test_overlay_never_carries_compass_identity():
    """COMPASS_DEV_ID* are hardware serial numbers.

    Carrying the aircraft's device IDs into the simulator produced a *different*
    pre-arm failure ("Compass not calibrated"), because the ID selected a slot
    the simulator had no calibration for. Identity is not a setting.
    """
    text = slp.overlay_text(keep_hover_throttle=True)
    for line in text.splitlines():
        if line.startswith("#") or not line.strip():
            continue
        name = line.split(",", 1)[0]
        assert not name.startswith("COMPASS_DEV_ID"), name
        assert not name.startswith("INS_"), name


def test_every_line_is_name_value():
    """A malformed line is silently ignored by the firmware, i.e. a no-op."""
    text = slp.overlay_text(keep_hover_throttle=True)
    parsed = slp.parse_parm(text)
    assert parsed, "overlay must not be empty"
    for line in text.splitlines():
        if line.startswith("#"):
            continue
        if not line.strip():
            continue
        assert line.count(",") == 1, line


def test_output_is_sorted_for_a_readable_diff():
    names = [
        line.split(",", 1)[0]
        for line in slp.overlay_text().splitlines()
        if line and not line.startswith("#")
    ]
    assert names == sorted(names)


def test_writes_the_file_and_refuses_to_write_a_broken_one(tmp_path, monkeypatch):
    out = tmp_path / "launch.parm"
    assert slp.main(["-o", str(out)]) == 0
    assert out.exists()
    assert slp.parse_parm(out.read_text())["COMPASS_USE"] == "0"

    # A malformed overlay must not reach disk: parse_parm is called before write.
    monkeypatch.setattr(slp, "overlay_text", lambda *a, **k: "BROKEN_LINE\n")
    bad = tmp_path / "bad.parm"
    with pytest.raises(ValueError):
        slp.main(["-o", str(bad)])
    assert not bad.exists()
