"""Tests for tools/param_port.py -- the aircraft-to-newer-firmware projector.

The tool exists because a flash silently drops parameters. The first version
compared against ONE target dump and got `ANGLE_MAX` wrong: that dump omitted a
name the firmware has, so the aircraft's 4500 was replaced by the default 3000
and nothing said so. These tests therefore check the projector against the REAL
dumps on disk, not against fixtures built from the same belief as the code --
a test written from the same assumption as the bug cannot catch it.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import param_port  # noqa: E402


def write(tmp_path, name, text):
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")
    return p


# --- parsing ---------------------------------------------------------------


def test_reads_all_three_formats_and_skips_comments(tmp_path):
    """Comma (backup), whitespace (mav.parm) and tab all occur in this repo."""
    p = write(tmp_path, "a.parm", "# c\nA,1\nB 2\nC\t3\n\nD,4\n")
    assert param_port.read_parm(p) == {"A": "1", "B": "2", "C": "3", "D": "4"}


def test_value_is_never_reformatted(tmp_path):
    """A float printed as 0.1 instead of 0.100000001 has changed."""
    p = write(tmp_path, "a.parm", "X,0.10000000149011612\n")
    assert param_port.read_parm(p)["X"] == "0.10000000149011612"


def test_mav_parm_float_is_preserved(tmp_path):
    """mav.parm writes 6 decimals; the string must survive as written."""
    p = write(tmp_path, "m.parm", "ACRO_BAL_PITCH   1.000000\n")
    assert param_port.read_parm(p) == {"ACRO_BAL_PITCH": "1.000000"}


# --- classification --------------------------------------------------------


def test_classifies_survive_lost_and_rename():
    aircraft = {"KEEP": "1", "GONE": "2", "OLD": "3"}
    target = {"KEEP": "9", "NEW": "10"}
    r = param_port.port(aircraft, target, {"OLD": "NEW"})
    assert r["survive"] == ["KEEP"]
    assert r["lost"] == ["GONE"]
    assert r["renamed"] == ["OLD->NEW"]


def test_a_rename_whose_destination_is_absent_is_counted_as_lost():
    """Not a rename: the meaning is gone, and hiding that would be the bug."""
    r = param_port.port({"OLD": "3"}, {"OTHER": "1"}, {"OLD": "MISSING"})
    assert r["renamed"] == []
    assert r["lost"] == ["OLD"]
    assert r["lost_renames"] == ["OLD"]


def test_renames_are_version_pair_specific():
    """ANGLE_MAX survives into 4.6; the rename to ATC_ANGLE_MAX is 4.6 -> 4.8 only."""
    assert param_port.renames_for("3.6", "4.6") == {}
    assert "ANGLE_MAX" in param_port.renames_for("4.6", "4.8")


# --- the defect that motivated the rewrite ---------------------------------


def test_angle_max_is_carried_into_4_6_under_its_own_name():
    """The aircraft's 4500 lean limit must reach 4.6 as ANGLE_MAX.

    It was emitted as ATC_ANGLE_MAX (a name 4.6 does not have), so the line was
    discarded and SITL fell back to 3000. Asserted against the real dumps.
    """
    aircraft = param_port.read_parm(param_port.AIRCRAFT)
    target = param_port.read_parm(param_port.TARGET_46)
    r = param_port.port(aircraft, target, param_port.renames_for("3.6", "4.6"))

    assert "ANGLE_MAX" in r["survive"]
    text = param_port.emit(aircraft, r["survive"], r["renamed"])
    assert f"ANGLE_MAX,{aircraft['ANGLE_MAX']}" in text.splitlines()
    assert "ATC_ANGLE_MAX" not in text


def test_the_two_target_dumps_disagree_so_neither_is_trusted_alone():
    """A non-empty disagreement is the reason the tool reads both.

    If this ever becomes empty, one dump has started duplicating the other and
    the 'lost' list can be trusted without qualification -- worth noticing.
    """
    a = param_port.read_parm(param_port.TARGET_46)
    b = param_port.read_parm(param_port.TARGET_48)
    d = param_port.disagreement(a, b)
    assert d["only_in_a"], "expected names the 4.8 dump omits, e.g. ANGLE_MAX"
    assert d["only_in_b"], "expected names 4.6 lacks, e.g. ATC_ANGLE_MAX"
    assert "ANGLE_MAX" in d["only_in_a"]
    assert "ATC_ANGLE_MAX" in d["only_in_b"]


def test_renames_in_the_table_are_visible_as_disagreement():
    """Every declared 4.6->4.8 rename must show up as a one-sided name.

    A rename entry that does not correspond to a real one-sided pair is either
    stale or wrong; either way it would discard a value silently.
    """
    a = param_port.read_parm(param_port.TARGET_46)
    b = param_port.read_parm(param_port.TARGET_48)
    d = param_port.disagreement(a, b)
    for old, new in param_port.renames_for("4.6", "4.8").items():
        assert old in d["only_in_a"], f"{old} should be 4.6-only"
        assert new in d["only_in_b"], f"{new} should be 4.8-only"


# --- agreement with the published report ------------------------------------


def test_projection_onto_4_8_reproduces_the_published_absent_count():
    """Against the 4.8 dump the tool must still agree with ABSENT_IN_4.8.txt.

    That report was measured by loading the backup into a real V4.8.0 SITL. The
    number is 266, and the 4.6 projection is NOT expected to match it -- which is
    itself the finding: the same aircraft loses 187 names to 4.6 and 266 to 4.8.
    """
    aircraft = param_port.read_parm(param_port.AIRCRAFT)
    target = param_port.read_parm(param_port.TARGET_48)
    r = param_port.port(aircraft, target, param_port.renames_for("3.6", "4.8"))
    assert len(r["lost"]) + len(r["renamed"]) == 266

    report = (param_port.ROOT / "params" / "ABSENT_IN_4.8.txt").read_text(encoding="utf-8")
    assert "absent: 266" in report


def test_committed_4_6_file_matches_the_tool(tmp_path):
    """The committed .parm must be what the tool produces today, not a stale copy."""
    committed = param_port.ROOT / "params" / "sitl_4.6_from_aircraft.parm"
    if not committed.exists():
        pytest.skip("not generated yet")
    aircraft = param_port.read_parm(param_port.AIRCRAFT)
    target = param_port.read_parm(param_port.TARGET_46)
    r = param_port.port(aircraft, target, param_port.renames_for("3.6", "4.6"))
    fresh = param_port.emit(aircraft, r["survive"], r["renamed"])
    assert committed.read_text(encoding="utf-8") == fresh
