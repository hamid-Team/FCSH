"""Raspberry Pi Zero 2W companion computer.

Component test for pizero. What can be verified without the part is checked
here; what needs it is marked `hardware` and skips with a reason when absent.

Documented in the chapters each check names.
"""

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def test_link_tool_exists():
    """The SERIAL2 verification tool exists; the link was never proved."""
    assert (ROOT / "code" / "verify_serial2_pi.py").exists()


def test_open_work_records_the_gap():
    src = (ROOT / "NOTES" / "OPEN_WORK.md").read_text()
    assert "Pi Zero" in src and "SERIAL2" in src


@pytest.mark.hardware
def test_no_serial2_proof_is_claimed():
    pytest.skip("the Pi Zero SERIAL2 link was never proved end to end; "
                "run code/verify_serial2_pi.py on the Pi to attempt it")
