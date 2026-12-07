"""6-channel RC transmitter and receiver.

Component test for rc. What can be verified without the part is checked
here; what needs it is marked `hardware` and skips with a reason when absent.

Documented in the chapters each check names.
"""

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def test_channel_count_constraint_is_recorded():
    """This radio has six channels; RC7 does not exist on it.

    Recorded because the Pico's command path was designed around RC7, and a
    future reader will otherwise expect it to work.
    """
    src = (ROOT / "docs" / "ARMING.md").read_text()
    assert "six" in src.lower()
    assert "RC7" in src


def test_fs_thr_deadlock_is_recorded():
    """c26: no FS_THR_VALUE satisfies both constraints on this radio."""
    src = (ROOT / "docs" / "ARMING.md").read_text()
    assert "989" in src and "1000" in src
