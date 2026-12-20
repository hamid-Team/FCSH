"""The parameter table in tools/report_params.py must match the aircraft.

The table once listed SERVO1..4_FUNCTION as 33/34/35/36, the ordering that had
been wrongly assumed (1 FR, 2 RR, 3 RL, 4 FL). The aircraft is 33/36/34/35,
established by physical motor tests and recorded in NOTES/OPEN_WORK.md; the
wrong table produced a false alarm ("3 parameters differ") against a correct
aircraft. This pins the measured values so the mistake cannot return.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import report_params as rp  # noqa: E402


def test_motor_map_matches_the_measured_aircraft():
    # Quad-X, measured: drive test-order 1 -> front-right, 2 -> rear-left,
    # 3 -> front-left, 4 -> rear-right.
    assert rp.EXPECTED["SERVO1_FUNCTION"][0] == 33  # FR
    assert rp.EXPECTED["SERVO2_FUNCTION"][0] == 36  # RL
    assert rp.EXPECTED["SERVO3_FUNCTION"][0] == 34  # FL
    assert rp.EXPECTED["SERVO4_FUNCTION"][0] == 35  # RR


def test_motor_map_is_not_the_old_wrong_ordering():
    vals = [rp.EXPECTED[f"SERVO{i}_FUNCTION"][0] for i in range(1, 5)]
    assert vals != [33, 34, 35, 36], "the wrongly assumed ordering is back"


def test_frame_and_arming_checks_are_pinned():
    assert rp.EXPECTED["FRAME_TYPE"][0] == 1
    assert rp.EXPECTED["FRAME_CLASS"][0] == 1
    assert rp.EXPECTED["ARMING_CHECK"][0] == 1
