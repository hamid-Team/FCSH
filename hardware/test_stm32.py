"""STM32F303 running Zephyr.

Component test for stm32. What can be verified without the part is checked
here; what needs it is marked `hardware` and skips with a reason when absent.

Documented in the chapters each check names.
"""

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def test_work_is_in_the_companion_repo():
    src = (ROOT / "NOTES" / "OPEN_WORK.md").read_text()
    assert "zephyr-drone-apps" in src


@pytest.mark.hardware
def test_board_not_reachable_from_this_host():
    pytest.skip("the STM32 is built and flashed from the Zephyr workspace; "
                "it has no USB interface this repository can drive")
