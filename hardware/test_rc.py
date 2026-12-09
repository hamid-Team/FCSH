"""6-channel RC transmitter and receiver.

Component test for rc. What can be verified without the part is checked
here; what needs it is marked `hardware` and skips with a reason when absent.

Documented in the chapters each check names.
"""

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def test_channel_count_constraint_is_recorded():
    """This radio has six channels; RC7 does not exist on it.

    Recorded because the Pico's command path was designed around RC7, and a
    future reader will otherwise expect it to work.
    """
    src = (ROOT / "docs" / "ARMING.md").read_text()
    assert "six" in src.lower()
    assert "RC7" in src


def test_fs_thr_deadlock_is_recorded():
    """c26: no FS_THR_VALUE satisfies both constraints on this radio."""
    src = (ROOT / "docs" / "ARMING.md").read_text()
    assert "989" in src and "1000" in src


def test_intermittent_failsafe_is_recorded():
    """The link drops to failsafe values while the transmitter is powered (ARMING §6)."""
    src = (ROOT / "docs" / "ARMING.md").read_text()
    assert "FAILSAFE/FROZEN" in src
    assert "pre-arm that passes does not prove" in src.lower().replace("### a ", "")


@pytest.mark.hardware
def test_rc_channels_follow_the_sticks(autopilot):
    """Throttle must move when the stick moves.

    Frozen at 999-1000 with transmitter power on means the receiver is sending
    failsafe values, not that the stick is idle. Skips rather than passes when
    the stick was not moved during the window: a quiet stick and a dead link
    are different things and this test must not conflate them.
    """
    import time

    autopilot.mav.request_data_stream_send(
        autopilot.target_system, autopilot.target_component, 6, 20, 1)
    lo, hi, n = 9999, 0, 0
    end = time.time() + 15
    while time.time() < end:
        rc = autopilot.recv_match(type="RC_CHANNELS", blocking=False)
        if not rc:
            time.sleep(0.01)
            continue
        n += 1
        if rc.chan3_raw:
            lo, hi = min(lo, rc.chan3_raw), max(hi, rc.chan3_raw)
    if n == 0:
        pytest.skip("no RC_CHANNELS -- receiver not connected")

    # An idle stick and a dead link both show one value. They are different
    # faults and this test must not conflate them, so it asks the receiver to
    # tell us which: a live link keeps its values moving by a microsecond or
    # two with the transmitter on, while a held failsafe frame is bit-identical.
    snapshots = set()
    end = time.time() + 3
    while time.time() < end:
        rc = autopilot.recv_match(type="RC_CHANNELS", blocking=False)
        if rc:
            snapshots.add((rc.chan1_raw, rc.chan2_raw, rc.chan3_raw, rc.chan4_raw))
        else:
            time.sleep(0.01)

    if hi - lo <= 50:
        if len(snapshots) <= 1:
            # bit-identical frames: the receiver is holding, which is the
            # signal this test exists to catch
            assert False, (
                f"throttle pinned at {lo}..{hi} over {n} samples, and all "
                "frames were bit-identical -- the receiver is holding a stale "
                "frame, not reporting an idle stick (ARMING §6)"
            )
        pytest.skip(
            "all four sticks idle during the window -- cannot verify movement "
            "without a hand on the transmitter, and a still stick is not a fault"
        )


def test_safety_switch_gate_cannot_be_masked():
    """ARMING.md §5: the switch check runs whatever ARMING_CHECK says.

    Recorded because the obvious responses (clear the bitmask, set
    BRD_SAFETYENABLE) both look like they should work and neither does.
    """
    src = (ROOT / "docs" / "ARMING.md").read_text()
    assert "BRD_SAFETYENABLE" in src
    assert "latch trap" in src.lower()
    # The readings that were wrong first must stay recorded, or the next
    # reader repeats them.
    assert "is inverted" in src
    assert "bit 128 is not the switch" in src
    # And the trap that looks like a fix: arming with the LED flashing.
    assert "is not a fixed switch" in src
