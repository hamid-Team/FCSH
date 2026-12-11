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
    lo, hi, n, chancount = 9999, 0, 0, None
    end = time.time() + 15
    while time.time() < end:
        rc = autopilot.recv_match(type="RC_CHANNELS", blocking=False)
        if not rc:
            time.sleep(0.01)
            continue
        n += 1
        if rc.chan3_raw:
            lo, hi = min(lo, rc.chan3_raw), max(hi, rc.chan3_raw)
        if rc.chancount:
            chancount = rc.chancount
    if n == 0:
        pytest.skip("no RC_CHANNELS -- receiver not connected")
    if chancount == 0 or hi == 0:
        # Frames arrive but carry nothing: the receiver is unpowered, or the
        # transmitter is off. That is not a stale hold and not an idle stick,
        # and reporting it as either was wrong -- it printed 9999..0, which are
        # this test's own sentinels.
        pytest.skip(
            "RC_CHANNELS carry no values (chancount=0) -- receiver unpowered or "
            "transmitter off; nothing to measure"
        )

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


def test_bench_status_matches_its_own_results():
    """A stale status line is worse than none: it discredits the file.

    BENCH.md said "not yet performed" at the top while recording Stage 3 as
    performed below, for five days. This ties the header to the result rather
    than trusting whoever edits next.
    """
    src = (ROOT / "docs" / "BENCH.md").read_text()
    performed = "performed 2026-12-04" in src
    header_claims_not_done = "Status: not yet performed" in src
    assert performed, "Stage 3 result section is missing"
    assert not header_claims_not_done, (
        "header says 'not yet performed' while the file records Stage 3 as "
        "performed -- fix the header, not the assertion"
    )


def test_probing_the_switch_by_arming_is_recorded_as_unsafe():
    """ARMING.md §5: on this aircraft every arm attempt succeeds, so a probe
    that arms once per LED position leaves it armed and spinning at
    MOT_SPIN_ARM. That was observed on 2026-12-08 (all four motors at 1100 us)."""
    src = (ROOT / "docs" / "ARMING.md").read_text()
    assert "Do not probe the switch by arming" in src
    assert "MOT_SPIN_ARM" in src
    assert "1100" in src


def test_real_data_replay_result_is_recorded():
    """BENCH.md Stage 0: the parity result that was never produced before.

    Recorded with its numbers so a later reader can tell it was measured on
    real motion rather than asserted over synthetic input.
    """
    src = (ROOT / "docs" / "BENCH.md").read_text()
    assert "Stage 0" in src
    assert "725.8" in src and "735.8" in src     # the window, from a real log
    assert "+1.918" in src                        # theta_x actually adapted
    assert "0 of 3998" in src                     # nothing railed
    assert "drifts" in src                        # the ratchet, measured


def test_motor_test_order_is_documented_before_it_is_run():
    """ARMING-adjacent trap recorded 2026-12-09.

    MAV_CMD_DO_MOTOR_TEST takes a test order, not a servo number: on QUAD/X the
    order is 1,3,4,2 mapping to servos 1,2,3,4. Comparing the two looks like a
    wiring fault, and three ESC wires were moved on that misreading.
    """
    src = (ROOT / "docs" / "BENCH.md").read_text()
    assert "test order is not the servo number" in src
    assert "NOT 2" in src or "NOT 3" in src   # the add_motor table is quoted
    assert "MOT_SPIN_MIN" in src              # the 8% trap
    assert "same step as the arm" in src      # never leave it armed


def test_switch_fault_is_recorded_as_needing_a_part():
    """Five sessions of testing are summarised here so the next reader does not
    repeat them: the switch LED and the Pixhawk LED both respond, and the arming
    gate still never does. That is a faulty board, not a setting."""
    src = (ROOT / "NOTES" / "OPEN_WORK.md").read_text()
    assert "Safety switch board faulty" in src
    assert "refuses blinking / arms solid" in src      # the acceptance test
    assert "must not fly" in src


def test_motor_rotation_table_matches_the_source():
    """The X-frame directions, as read from AP_MotorsMatrix.cpp:381-385.

    A first version of this table had 1/2 clockwise and 3/4 counter-clockwise
    and nearly caused M1's wires to be swapped on a correct aircraft. The
    direction is the YAW_FACTOR argument, not a frame diagram.
    """
    src = (ROOT / "docs" / "BENCH.md").read_text()
    assert "YAW_FACTOR" in src
    # M1 and M2 are CCW, M3 and M4 are CW, in that order in the table
    start = src.index("| M1 | front right |")
    block = src[start:start + 500]
    assert "M1 | front right | **CCW**" in block
    assert "M2 | rear right | **CCW**" in block
    assert "M3 | rear left | **CW**" in block
    assert "M4 | front left | **CW**" in block
    # and the mistake must stay recorded
    assert "published backwards once" in src


def test_x_frame_corners_are_calibrated_not_guessed():
    """BENCH.md records the angle convention and the resulting corners.

    Two session errors came from reading corners out of the X-frame angles
    without calibrating on the PLUS frame. M2 was called rear-right and M4
    front-left; the truth is the opposite in both.
    """
    src = (ROOT / "docs" / "BENCH.md").read_text()
    assert "cosf(radians(angle + 90))" in src
    assert "negative | **right**" in src
    assert "M2 | -135 | **rear left**" in src
    assert "M4 | 135 | **rear right**" in src
    assert "33, 34, 35, 36" in src


def test_motor_chain_verified_result_is_recorded():
    """The four confirmed corners and directions, and the disarm rule."""
    src = (ROOT / "docs" / "BENCH.md").read_text()
    assert "Motor chain: verified 2026-12-09" in src
    assert "| M1 | 1 | B front right | CCW |" in src
    assert "| M4 | 4 | D rear right | CW |" in src
    assert "left the aircraft armed twice" in src
    assert "confirmed disarm" in src


def test_pico_and_lidar_interference_is_recorded():
    """ARMING.md-adjacent hardware finding, 2026-12-10.

    The TF-Luna read 0 cm / a fixed 16 cm with the Pico on SERIAL4, and read
    0.08-0.89 m OK with the Pico unplugged. Recorded because the next person
    will plug the Pico back in and lose the lidar without knowing why.
    """
    src = (ROOT / "NOTES" / "OPEN_WORK.md").read_text()
    # The original claim was withdrawn after measurement showed both working.
    assert "TF-Luna failure blamed on the Pico" in src
    assert "Both work together" in src
    assert "The interference entry is withdrawn" in src


def test_held_frame_with_sagging_pack_is_recorded():
    """Three freezes in one day, one of which survived a reboot (2026-12-10).

    The recurrence is the point: a held frame was treated twice as a glitch to
    power-cycle away. It is now recorded as a condition that blocks flight until
    the sticks hold on a full pack.
    """
    src = (ROOT / "NOTES" / "OPEN_WORK.md").read_text()
    assert "Receiver holds a stale frame when the transmitter pack sags" in src
    assert "three times in one day" in src
    assert "must not be flown until the sticks hold" in src


def test_usb_and_battery_faults_are_recorded():
    """Two faults from 2026-12-10 that will otherwise be re-diagnosed from scratch.

    The Pixhawk's USB died after interrupted uploads while the FMU kept running
    over SiK; the pack was flattened by hours of idle debugging. Both are
    recorded with the evidence that distinguishes them from a bricked board and
    a monitor fault respectively.
    """
    src = (ROOT / "NOTES" / "OPEN_WORK.md").read_text()
    assert "Pixhawk USB stopped enumerating" in src
    assert "FMU is **not** bricked" in src
    assert "Battery deeply discharged" in src
    assert "2.47 V per cell" in src


def test_plant_id_roll_steps_are_recorded():
    """The first real roll-rate data on this aircraft, 2026-12-11.

    Recorded because the way it was obtained matters: the IMU only reported
    tilt once the accelerometer was calibrated by really turning the aircraft,
    and the compass pair had to be reduced to one before arming.
    """
    src = (ROOT / "NOTES" / "OPEN_WORK.md").read_text()
    flat = " ".join(src.split())
    # the row was replaced when the fit ran; keep the facts it carried
    assert "INS_ACC_ID = 1246218" in flat
    assert "COMPASS_USE2 = 0" in flat
    assert "0.125 rad/s" in flat           # the spread the loop matched


def test_plant_fit_result_and_its_rejection_are_recorded():
    """The fit ran and was rejected at 41 % NRMSE (2026-12-11).

    Recorded because a plausible-looking tau of 43 ms is exactly the kind of
    number that gets quoted without its residual. The record keeps them
    together.
    """
    src = (ROOT / "NOTES" / "OPEN_WORK.md").read_text()
    flat = " ".join(src.split())
    assert "cannot identify the plant at all" in flat
    assert "+0.991" in flat                     # the loop hid the plant
    assert "retracted as an estimate" in flat    # 43 ms withdrawn
    assert "identify_plant.py` read the wrong GYR2 column" in flat


def test_flysky_has_no_detectable_failsafe_by_either_route():
    """PPM gives failsafe = stick minimum (c26); the digital mode holds the
    values but does not set the status bit (2026-12-11). A radio that cannot
    signal failsafe is a reason not to fly, not a parameter to change."""
    src = (ROOT / "NOTES" / "OPEN_WORK.md").read_text()
    flat = " ".join(src.split())
    assert "FS-iA6B digital output does not signal failsafe" in flat
    assert "chancount 14" in flat
    assert "cannot provide a failsafe ArduPilot can detect" in flat
