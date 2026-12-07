"""RTL-SDR (R820T), receive only.

Component test for rtlsdr. What can be verified without the part is checked
here; what needs it is marked `hardware` and skips with a reason when absent.

Documented in the chapters each check names.
"""

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def test_role_is_documented():
    """It is the intended observation radio for the transmit-and-observe test."""
    src = (ROOT / "data" / "sdr" / "README.md").read_text()
    assert "RTL" in src or "second" in src.lower()


@pytest.mark.hardware
def test_rtl_present(tool):
    if not tool["rtl_power"]:
        pytest.skip("rtl_power not installed")
    import subprocess
    r = subprocess.run(["rtl_test", "-t"], capture_output=True, text=True, timeout=15)
    if "No supported devices" in (r.stdout + r.stderr):
        pytest.skip("no RTL-SDR attached")
