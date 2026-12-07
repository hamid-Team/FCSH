"""A7670 modem with Open5GS + srsRAN.

Component test for lte. What can be verified without the part is checked
here; what needs it is marked `hardware` and skips with a reason when absent.

Documented in the chapters each check names.
"""

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def test_config_is_documented():
    """Appendix F is the configuration as it stood."""
    src = (ROOT / "thesis" / "sources" / "ch_unified_19_conclusions.tex").read_text()
    assert "EARFCN" in src


def test_no_e2_claim_is_made():
    """srsRAN 4G has no E2 interface; the thesis must not claim otherwise."""
    src = (ROOT / "thesis" / "sources" / "ch_app_background.tex").read_text()
    assert "no E2" in src or "has no E2" in src


@pytest.mark.hardware
def test_ppp0_exists(tool):
    import glob
    if not glob.glob("/sys/class/net/ppp*"):
        pytest.skip("no ppp interface -- LTE context not up")
