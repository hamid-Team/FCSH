"""Tests for tools/param_port.py -- the aircraft-to-newer-firmware projector.

The tool exists because a flash silently drops parameters. A test that only
checked "it produced a file" would not catch the failure that matters: a name
carried into the wrong firmware, or a value reformatted on the way through.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import param_port  # noqa: E402


def write(tmp_path, name, text):
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")
    return p


def test_reads_comma_and_space_and_skips_comments(tmp_path):
    p = write(tmp_path, "a.parm", "# c\nA,1\nB 2\nC\t3\n\nD,4\n")
    got = param_port.read_parm(p)
    assert got == {"A": "1", "B": "2", "C": "3", "D": "4"}


def test_value_is_never_reformatted(tmp_path):
    """A float printed as 0.1 instead of 0.100000001 has changed."""
    p = write(tmp_path, "a.parm", "X,0.10000000149011612\n")
    assert param_port.read_parm(p)["X"] == "0.10000000149011612"


def test_classifies_survive_lost_and_rename():
    aircraft = {"KEEP": "1", "GONE": "2", "ANGLE_MAX": "4500"}
    target = {"KEEP": "9", "ATC_ANGLE_MAX": "10"}
    r = param_port.port(aircraft, target)
    assert r["survive"] == ["KEEP"]
    assert r["lost"] == ["GONE"]
    assert r["renamed"] == ["ANGLE_MAX->ATC_ANGLE_MAX"]


def test_rename_only_applies_when_source_and_destination_both_exist():
    """A rename against a firmware that lacks the new name must not invent it."""
    r = param_port.port({"ANGLE_MAX": "4500"}, {"OTHER": "1"})
    assert r["renamed"] == []
    assert r["lost"] == ["ANGLE_MAX"]
    assert r["lost_renames"] == ["ANGLE_MAX"]


def test_emit_writes_only_names_the_target_accepts(tmp_path):
    aircraft = {"KEEP": "1", "GONE": "2", "ANGLE_MAX": "4500"}
    target = {"KEEP": "9", "ATC_ANGLE_MAX": "10"}
    r = param_port.port(aircraft, target)
    text = param_port.emit(aircraft, r["survive"], r["renamed"])
    assert "KEEP,1" in text
    assert "ATC_ANGLE_MAX,4500" in text
    assert "GONE" not in text
    # must not appear as its own line under the old name (it is a substring
    # of ATC_ANGLE_MAX, so compare line-wise)
    assert "ANGLE_MAX,4500" not in text.splitlines()


def test_repository_files_agree_with_the_published_absent_report():
    """The tool's count must match ABSENT_IN_4.8.txt, which was measured another way.

    That report was produced by loading the backup into a real V4.8.0 SITL and
    dumping what it holds. This asserts the projector reproduces the same total
    from the two files, so a change to either file cannot silently disagree with
    the published number.
    """
    aircraft = param_port.read_parm(param_port.AIRCRAFT)
    target = param_port.read_parm(param_port.TARGET_DEFAULTS)
    r = param_port.port(aircraft, target)

    assert len(aircraft) == 831
    assert len(r["survive"]) + len(r["renamed"]) + len(r["lost"]) == len(aircraft)

    report = (param_port.ROOT / "params" / "ABSENT_IN_4.8.txt").read_text(encoding="utf-8")
    assert "absent: 266" in report
    assert len(r["lost"]) + len(r["renamed"]) == 266


def test_generated_file_matches_the_tool(tmp_path):
    """The committed .parm must be what the tool produces today, not a stale copy."""
    committed = param_port.ROOT / "params" / "sitl_4.6_from_aircraft.parm"
    if not committed.exists():
        return  # first run; the gate adds it
    aircraft = param_port.read_parm(param_port.AIRCRAFT)
    target = param_port.read_parm(param_port.TARGET_DEFAULTS)
    r = param_port.port(aircraft, target)
    fresh = param_port.emit(aircraft, r["survive"], r["renamed"])
    assert committed.read_text(encoding="utf-8") == fresh
