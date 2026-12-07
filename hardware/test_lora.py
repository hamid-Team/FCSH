"""DX-LR02 LoRa module.

Component test for lora. What can be verified without the part is checked
here; what needs it is marked `hardware` and skips with a reason when absent.

Documented in the chapters each check names.
"""

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def test_tooling_is_in_the_companion_repo():
    """The LoRa scripts live with the Zephyr work, not here."""
    guide = (ROOT / "README.md").read_text()
    assert "zephyr-drone-apps" in guide
