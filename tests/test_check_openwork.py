"""Tests for scripts/check_openwork.py.

The script guards NOTES/OPEN_WORK.md, the file this project uses to keep defects
visible. Its purpose is narrow: a row may not be marked Closed without a date and
some evidence. These tests exercise each rule, and -- in the same spirit as
tests/test_check_tracked_imports.py -- they test the FAILING cases, because a
check that has only ever passed proves nothing.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import check_openwork as cow  # noqa: E402

HEADER = "| Item | Ref | Status |\n| --- | --- | --- |\n"


def run(tmp_path, rows):
    p = tmp_path / "NOTES.md"
    p.write_text(HEADER + rows)
    argv = sys.argv
    sys.argv = ["x", "--file", "NOTES.md", "--root", str(tmp_path)]
    try:
        return cow.main()
    finally:
        sys.argv = argv


def test_closed_with_date_and_measurement_passes(tmp_path):
    assert run(tmp_path, "| a | x | **Closed 2026-01-02.** measured 12.5 Hz |\n") == 0


def test_closed_without_date_fails(tmp_path):
    assert run(tmp_path, "| a | x | **Closed.** measured 12.5 Hz |\n") == 1


def test_closed_without_evidence_fails(tmp_path):
    assert run(tmp_path, "| a | x | **Closed 2026-01-02.** it is fixed |\n") == 1


def test_closed_but_contradictory_fails(tmp_path):
    assert run(tmp_path, "| a | x | **Closed 2026-01-02.** 12.5 Hz, not resolved |\n") == 1


def test_open_row_needs_nothing(tmp_path):
    """An open item is a statement of absence; demanding evidence would invite
    inventing it."""
    assert run(tmp_path, "| a | x | **Open** — nothing yet |\n") == 0
    assert run(tmp_path, "| a | x | **Recorded.** noted, no fix |\n") == 0


def test_a_commit_or_a_tracked_path_counts_as_evidence(tmp_path):
    (tmp_path / "tools").mkdir()
    (tmp_path / "tools" / "thing.py").write_text("x = 1\n")
    assert run(tmp_path, "| a | x | **Done 2026-01-02.** commit 1d5e540 |\n") == 0
    assert run(tmp_path, "| b | x | **Done 2026-01-02.** see tools/thing.py |\n") == 0


def test_errata_reference_counts_as_evidence(tmp_path):
    assert run(tmp_path, "| a | x | **Closed 2026-01-02.** superseded by c33 |\n") == 0


def test_a_duplicated_row_fails(tmp_path):
    """The real file once held two identical rows and no gate noticed."""
    row = "| same | x | **Open** - nothing |\n"
    assert run(tmp_path, row + row) == 1


def test_the_real_file_passes():
    """The project's own OPEN_WORK.md must satisfy the gate it now enforces."""
    argv = sys.argv
    sys.argv = ["x", "--root", str(ROOT)]
    try:
        assert cow.main() == 0
    finally:
        sys.argv = argv
