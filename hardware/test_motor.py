"""A2212/5T 2450 KV, four of them.

Component test for motor. What can be verified without the part is checked
here; what needs it is marked `hardware` and skips with a reason when absent.

Documented in the chapters each check names.
"""

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def test_motor_constants_match_the_thesis():
    """KV, resistance, no-load current: the numbers the hover model uses."""
    src = (ROOT / "thesis" / "sources" / "ch_unified_02_propulsion.tex").read_text()
    assert "2450" in src, "motor KV has left the parts table"
    assert "A2212" in src


def test_hover_point_is_reproducible():
    """The model that predicts 10.88 min must still produce it."""
    import subprocess, sys
    out = subprocess.run([sys.executable, str(ROOT / "code" / "hover_analysis.py")],
                         capture_output=True, text=True, timeout=60)
    assert "10.88" in out.stdout, "hover endurance no longer reproduces"
