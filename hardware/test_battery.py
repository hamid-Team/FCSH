"""HRB 3S 1300 mAh pack with INA219 / monitor.

Component test for battery. What can be verified without the part is checked
here; what needs it is marked `hardware` and skips with a reason when absent.

Documented in the chapters each check names.
"""

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def test_capacity_mismatch_is_recorded():
    """5200 mAh configured for a 1300 mAh pack (Ch 9)."""
    src = (ROOT / "thesis" / "sources" / "ch_unified_07_params.tex").read_text()
    assert "5200" in src


def test_monitor_off_is_recorded():
    src = (ROOT / "thesis" / "sources" / "ch_unified_07_params.tex").read_text()
    assert "BATT\\_MONITOR" in src


@pytest.mark.hardware
def test_battery_monitor_is_configured(param):
    v = param("BATT_MONITOR")
    assert v is not None, "no BATT_MONITOR reply"
    assert v != 0.0, "BATT_MONITOR is 0 -- no battery object exists (Ch 9)"


@pytest.mark.hardware
def test_battery_voltage_is_sensed(autopilot):
    """A configured monitor that reads 0 mV is a fault, not a healthy pack.

    ArduPilot reports the disconnected-pack case as 'healthy' at 0 V, so the
    health flag proves nothing. The voltage itself does (ARMING §4).
    """
    import time

    autopilot.mav.request_data_stream_send(
        autopilot.target_system, autopilot.target_component, 2, 5, 1
    )
    end = time.time() + 8
    s = None
    while time.time() < end:
        s = autopilot.recv_match(type="SYS_STATUS", blocking=True, timeout=3)
        if s:
            break
    assert s is not None, "no SYS_STATUS"
    assert s.voltage_battery > 9000, (
        f"pack reads {s.voltage_battery} mV with BATT_MONITOR configured. "
        "Before calling this a hardware fault, reboot and read again: a "
        "parameter write is not an actuator change, and a monitor set in the "
        "running firmware reported 0 mV until a reboot (ARMING §4)"
    )
