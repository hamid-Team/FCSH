"""SiK 433 MHz telemetry radio.

Component test for sik. What can be verified without the part is checked
here; what needs it is marked `hardware` and skips with a reason when absent.

Documented in the chapters each check names.
"""

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def test_protocol_reference_exists():
    """Chapter 27 is the link-design chapter; the SiK rate is its subject."""
    src = (ROOT / "thesis" / "sources" / "ch_theory_06_link.tex").read_text()
    assert "SiK" in src or "433" in src
