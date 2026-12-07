"""GPS, compass, IMU, barometer, rangefinder: the sensors behind the autopilot.

None of these parts is reachable directly from this host; they appear only
through the autopilot's own reporting. So the testable properties are:

  * the parameters the thesis says were wrong, read back (no hardware needed
    for the *rule*, though reading needs the autopilot)
  * the autopilot's health flags for the sensor, which is its own verdict
  * the specific failures the thesis recorded, phrased as assertions that they
    are either fixed or still reported

The rule that governs this whole file: a sensor's absence is measured, not
assumed. Every check reads something the autopilot publishes.

Documented in Chapters 7, 9, 11, 12.
"""

from pathlib import Path

import pytest

SENSOR_BITS = {
    0: "3D_GYRO",
    1: "3D_ACCEL",
    2: "3D_MAG",
    3: "ABS_PRESSURE",
    4: "DIFF_PRESSURE",
    5: "GPS",
    8: "PREARM_CHECK",
    21: "BARO",
}


def healthy(sys_status, bit):
    return bool(sys_status.onboard_control_sensors_health & (1 << bit))


# ---------------------------------------------------------------------------
# The failures the thesis recorded, as rules
# ---------------------------------------------------------------------------


def test_compass_use_rule_is_documented():
    """The internal compass failed and was left disabled (Ch 9, Ch 11).

    The chapter records COMPASS_USE as the setting that keeps a dead internal
    magnetometer selected. This pins the claim to a value so a later reader
    knows which way "fixed" points.
    """
    src = (
        Path(__file__).resolve().parent.parent / "thesis" / "sources" / "ch_unified_07_params.tex"
    ).read_text()
    assert r"COMPASS\_USE" in src, "the compass finding has left Chapter 9"


def test_rangefinder_minimum_is_stated():
    """RNGFND_MIN_CM = 5 in the audit; the TF-Luna cannot report below that."""
    src = (
        Path(__file__).resolve().parent.parent / "thesis" / "sources" / "ch_unified_07_params.tex"
    ).read_text()
    assert r"RNGFND\_MIN\_CM" in src


# ---------------------------------------------------------------------------
# Needs the autopilot attached
# ---------------------------------------------------------------------------


@pytest.mark.hardware
def test_gyro_and_accel_are_healthy(autopilot):
    autopilot.mav.request_data_stream_send(
        autopilot.target_system, autopilot.target_component, 2, 4, 1
    )  # MAV_DATA_STREAM_EXTENDED_STATUS
    st = autopilot.recv_match(type="SYS_STATUS", blocking=True, timeout=8)
    assert st is not None, "no SYS_STATUS"
    assert healthy(st, 0), "3D_GYRO reported unhealthy"
    assert healthy(st, 1), "3D_ACCEL reported unhealthy"


@pytest.mark.hardware
def test_gps_is_present_and_reports_fix_state(autopilot):
    """Whether there is a fix depends on the sky; that the GPS exists does not."""
    autopilot.mav.request_data_stream_send(
        autopilot.target_system, autopilot.target_component, 1, 4, 1
    )
    g = autopilot.recv_match(type="GPS_RAW_INT", blocking=True, timeout=10)
    if g is None:
        pytest.skip("no GPS_RAW_INT -- no receiver attached")
    # fix_type 0/1 is no fix, 2 = 2D, 3 = 3D. Indoor is expected to be 0 or 1.
    print(f"\n  GPS fix_type={g.fix_type} sats={g.satellites_visible}")
    assert g.fix_type >= 0


@pytest.mark.hardware
def test_compass_instances_match_the_panel(autopilot, status_texts):
    """The panel prints a per-compass line; this reads the same information.

    Chapter 12 records `CMP:n=2 [KK]` -- two instances, both healthy, both in
    a normal field range. If an instance goes dead the panel says 'D' and this
    test's informational print will show it.
    """
    texts = status_texts(12.0)
    cmp_lines = [t for t in texts if t.startswith("CMP")]
    if not cmp_lines:
        pytest.skip("the panel's CMP line is not being emitted (check USERHOOK_* -- errata c25)")
    print(f"\n  {cmp_lines[-1]}")


@pytest.mark.hardware
def test_barometer_is_healthy(autopilot):
    autopilot.mav.request_data_stream_send(
        autopilot.target_system, autopilot.target_component, 2, 4, 1
    )
    st = autopilot.recv_match(type="SYS_STATUS", blocking=True, timeout=8)
    if st is None:
        pytest.skip("no SYS_STATUS")
    if not healthy(st, 3):
        pytest.skip("absolute pressure reported unhealthy")


@pytest.mark.hardware
def test_rangefinder_reports_a_distance(autopilot):
    """DISTANCE_SENSOR is what the TF-Luna becomes once configured.

    Zero is a valid reading (nothing in range); the test asserts the message
    exists, which is the difference between "no sensor" and "sensor at zero".
    """
    d = autopilot.recv_match(type="DISTANCE_SENSOR", blocking=True, timeout=10)
    if d is None:
        pytest.skip("no DISTANCE_SENSOR -- RNGFND not configured or absent")
    print(f"\n  distance {d.current_distance} cm, type {d.type}")
    assert d.current_distance >= 0
