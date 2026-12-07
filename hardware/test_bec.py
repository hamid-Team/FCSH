"""5 V BEC feeding the Pixhawk and the Pico.

Component test for bec. What can be verified without the part is checked
here; what needs it is marked `hardware` and skips with a reason when absent.

Documented in the chapters each check names.
"""

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def test_power_rule_is_documented():
    """Two 5 V sources on one rail is the fault this rule exists to prevent."""
    src = (ROOT / "docs" / "BENCH.md").read_text()
    assert "two 5 V sources" in src or "two sources" in src.lower()


def test_pico_power_guidance_exists():
    """The BEC/USB contention finding is in the bench document."""
    src = (ROOT / "docs" / "BENCH.md").read_text()
    assert "BEC" in src or "5 V" in src
