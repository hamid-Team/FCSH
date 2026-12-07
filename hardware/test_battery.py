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
    assert "BATT\_MONITOR" in src


@pytest.mark.hardware
def test_battery_monitor_is_configured(param):
    v = param("BATT_MONITOR")
    assert v is not None, "no BATT_MONITOR reply"
    assert v != 0.0, "BATT_MONITOR is 0 -- no battery object exists (Ch 9)"
