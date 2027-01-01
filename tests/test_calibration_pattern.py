"""The board pattern convention must mean one thing everywhere.

Three off-by-ones on 2027-01-01 all had the same shape: squares versus inner
corners. The calibration tool asked for 9x6 inner corners; the generator that
drew the board treated its --cols as squares and then looped one row and column
past that. Nine capture attempts were rejected as "board not found" while the
board was, in at least some of them, correctly framed.

These tests pin the convention: --cols/--rows are INNER CORNERS, the same as
OpenCV and as tools/calibrate_camera.py, and the generator draws exactly one
square more in each direction.
"""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GEN = (ROOT / "tools" / "make_checkerboard.py").read_text(encoding="utf-8")
CAL = (ROOT / "tools" / "calibrate_camera.py").read_text(encoding="utf-8")


def _defaults(source, flag):
    """The default value of an argparse option, read without importing the tool."""
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        if not any(isinstance(d, ast.Constant) and d.value == flag for d in node.args):
            continue
        for kw in node.keywords:
            if kw.arg == "default" and isinstance(kw.value, ast.Constant):
                return kw.value.value
    return None


def test_generator_and_calibrator_default_to_the_same_pattern():
    """Two tools with different defaults is how the board stopped being found."""
    assert _defaults(GEN, "--cols") == _defaults(CAL, "--cols"), (
        "the generator and the calibrator disagree on --cols"
    )
    assert _defaults(GEN, "--rows") == _defaults(CAL, "--rows"), (
        "the generator and the calibrator disagree on --rows"
    )


def test_the_generator_draws_one_more_square_than_inner_corners():
    """An 8-square-wide board has 7 inner corners, not 8."""
    assert "sq_cols, sq_rows = args.cols + 1, args.rows + 1" in GEN, (
        "the generator no longer converts inner corners to squares; a board it "
        "draws will have the wrong number of corners for the calibrator"
    )


def test_the_generator_loops_over_squares_not_corners():
    """The loops draw squares, so they must use the square counts."""
    assert "for r in range(sq_rows)" in GEN and "for c in range(sq_cols)" in GEN, (
        "the drawing loops no longer use the square counts, which drew an extra "
        "row and column on 2027-01-01"
    )


def test_the_rejection_message_states_the_pattern_actually_used():
    """A message that names 9x6 while 7x4 was requested is a lie in the log."""
    assert "9x6 board seen" not in CAL, (
        "the rejection message hard-codes 9x6 instead of the pattern in use"
    )
