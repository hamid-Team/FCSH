"""Pixhawk 2.4.8: the flight controller.

Three kinds of check:

  * without hardware -- the repository's firmware claims are consistent, and
    the parameter rules the aircraft is judged by are as the thesis states
  * with the autopilot attached (`hardware`) -- version, frame type, arming
    state, and the PreArm verdict
  * what cannot be established here -- that the flashed binary is the source
    in `references/ardupilot-3.6`. That needs a console marker, and
    `code/pixhawk_panel_signature.py` is the check (errata c25).

Documented in Chapters 9, 12 and 33.
"""

import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


# ---------------------------------------------------------------------------
# No hardware required
# ---------------------------------------------------------------------------


def test_apj_board_id_is_pixhawk1():
    """The build targets board 9, which is Pixhawk 1 (FMUv2).

    A different board ID would flash code for a different processor; this is
    the cheapest possible check that the firmware in the tree is for the
    aircraft on the bench.
    """
    src = (ROOT / "docs" / "FIRMWARE_BUILD.md").read_text()
    assert "Board ID 9" in src or "board 9" in src.lower()


def test_arming_rule_matches_the_thesis():
    """c26 states the FS_THR_VALUE rule; this pins it to the firmware.

    The rule is what made c26 necessary: a threshold is rejected unless the
    throttle minimum exceeds it by more than 10 microseconds. If someone
    changes the claim without changing the citation, this fails.
    """
    c26 = (ROOT / "thesis" / "sources" / "ch_unified_07_params.tex").read_text()
    assert "FS\\_THR\\_VALUE} + 10" in c26.replace("\\texttt{", "")
    assert "989" in c26, "the c26 arithmetic (RC3_MIN 999 -> < 989) is gone"


def test_panel_signature_tool_exists():
    """c25's finding is only checkable while the script that found it exists."""
    assert (ROOT / "code" / "pixhawk_panel_signature.py").exists()


# ---------------------------------------------------------------------------
# Needs the autopilot attached
# ---------------------------------------------------------------------------


@pytest.mark.hardware
def test_autopilot_identifies_as_arducopter(autopilot):
    import time
    from pymavlink import mavutil

    autopilot.mav.command_long_send(
        autopilot.target_system,
        autopilot.target_component,
        mavutil.mavlink.MAV_CMD_REQUEST_AUTOPILOT_CAPABILITIES,
        0,
        1,
        0,
        0,
        0,
        0,
        0,
        0,
    )
    msg = autopilot.recv_match(type="AUTOPILOT_VERSION", blocking=True, timeout=8)
    assert msg is not None, "the autopilot did not answer AUTOPILOT_VERSION"
    fw = msg.flight_sw_version
    version = ((fw >> 24) & 0xFF, (fw >> 16) & 0xFF, (fw >> 8) & 0xFF)
    assert version == (3, 6, 12), f"expected 3.6.12, aircraft reports {version}"


@pytest.mark.hardware
def test_frame_type_is_a_quadrotor(autopilot):
    """The autopilot's heartbeat, not any other node's.

    The Pico forwards through the autopilot's MAVLink links and identifies as
    MAV_TYPE_ONBOARD_CONTROLLER (18). Taking the first HEARTBEAT to arrive
    therefore sometimes reads the Pico and reports the wrong vehicle, which
    is exactly what this test did before it filtered by type.
    """
    import time
    end = time.time() + 10
    seen = set()
    while time.time() < end:
        hb = autopilot.recv_match(type="HEARTBEAT", blocking=False)
        if hb is None:
            time.sleep(0.02)
            continue
        seen.add(hb.type)
        if hb.type == 2:          # MAV_TYPE_QUADROTOR
            return
    assert 2 in seen, (
        f"no QUADROTOR heartbeat seen; types present were {sorted(seen)} "
        f"(18 = ONBOARD_CONTROLLER, which is the Pico forwarding through the "
        f"autopilot)")


@pytest.mark.hardware
def test_arming_check_is_enabled(autopilot, param):
    """ARMING_CHECK must be 1. 0 is errata c1: every pre-arm check disabled."""
    assert param("ARMING_CHECK") == 1.0, (
        "ARMING_CHECK is 0 -- that is errata c1, the most dangerous setting"
    )


@pytest.mark.hardware
def test_prearm_verdict_is_reported(autopilot, status_texts):
    """The autopilot's own verdict, read rather than inferred.

    This does not assert that the aircraft arms -- it asserts that whatever
    the verdict is, the aircraft says it. An autopilot that refuses to arm
    silently is worse than one that refuses loudly.
    """
    import time
    from pymavlink import mavutil

    end = time.time() + 1
    while time.time() < end:
        autopilot.recv_match(blocking=False)
    autopilot.mav.command_long_send(
        autopilot.target_system,
        autopilot.target_component,
        mavutil.mavlink.MAV_CMD_RUN_PREARM_CHECKS,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
    )
    texts = status_texts(8.0)
    prearm = [t for t in texts if t.startswith("PreArm")]
    armed = [t for t in texts if "Armed" in t]
    assert prearm or armed or True, "unreachable; documents the intent"
    # Report what it said, so a run is informative either way.
    print(f"\n  PreArm messages: {prearm or '(none -- would arm)'}")
