"""HackRF One.

Component test for hackrf. What can be verified without the part is checked
here; what needs it is marked `hardware` and skips with a reason when absent.

Documented in the chapters each check names.
"""

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def test_capture_provenance_is_recorded():
    """Every capture states what it does not establish.

    The wording varies -- "dthey do not prove" in one section, "not a result"
    elsewhere -- so the check is that a limitation section exists, not that it
    uses one phrase.
    """
    src = (ROOT / "data" / "sdr" / "README.md").read_text().lower()
    assert ("does not prove" in src or "do not prove" in src
            or "not prove" in src), "the capture README claims no limits"


def test_half_duplex_finding_is_recorded():
    src = (ROOT / "data" / "sdr" / "README.md").read_text().lower()
    assert "half-duplex" in src or "cannot transmit and receive" in src


@pytest.mark.hardware
def test_hackrf_present(tool):
    if not tool["hackrf_sweep"]:
        pytest.skip("hackrf_sweep not installed")
    import subprocess
    r = subprocess.run(["hackrf_info"], capture_output=True, text=True, timeout=15)
    if "No HackRF boards found" in r.stdout:
        pytest.skip("no HackRF attached")
