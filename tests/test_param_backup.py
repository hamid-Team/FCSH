"""Tests for the parameter backup: format, completeness, and restore read-back.

The tool exists because a 26-value health report was mistaken for a backup of
831 parameters. So these tests do not check that "a backup exists"; they check
the two properties that make one usable -- that the file round-trips exactly,
and that an incomplete download is reported as incomplete rather than saved
with a reassuring count.

The aircraft-facing functions are exercised against a fake link, so the
"announces 831, delivers 830" case is reproducible in CI without hardware.
"""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import param_backup as pb  # noqa: E402
import param_io as pio  # noqa: E402

# ---------------------------------------------------------------- format

SAMPLE = {
    "FRAME_CLASS": 1.0,
    "BATT_VOLT_MULT": 10.74,
    "MOT_THST_HOVER": 0.2720421552658081,
    "FS_THR_ENABLE": 1.0,
    "BATT_LOW_VOLT": 10.8,
}


def test_round_trip_is_exact():
    b = pb.parse(pb.to_text(SAMPLE, source="/dev/ttyACM0"))
    assert b.values == SAMPLE
    assert b.source == "/dev/ttyACM0"


def test_integral_values_have_no_decimal_point():
    # so the file reads like ArduPilot's own dumps
    text = pb.to_text({"FRAME_CLASS": 1.0, "FS_THR_ENABLE": 1.0})
    assert "FRAME_CLASS,1" in text
    assert "FRAME_CLASS,1.0" not in text


def test_awkward_float_survives_exactly():
    # repr is the only text form that reparses to the same float
    v = 0.2720421552658081
    assert pb.parse(pb.to_text({"MOT_THST_HOVER": v})).values["MOT_THST_HOVER"] == v


def test_names_are_sorted_so_a_diff_is_a_change():
    a = pb.to_text({"B": 1.0, "A": 2.0})
    b = pb.to_text({"A": 2.0, "B": 1.0})
    assert a == b


def test_save_refuses_to_write_an_empty_backup(tmp_path):
    """An empty file named like a backup is the exact failure this module
    exists to prevent; it must be refused, and no file left behind."""
    out = tmp_path / "empty.parm"
    with pytest.raises(pb.BackupError):
        pb.save(out, {})
    assert not out.exists()


def test_save_re_reads_what_it_wrote(tmp_path):
    out = tmp_path / "d" / "p.parm"
    b = pb.save(out, SAMPLE, source="t")
    assert out.exists() and b.values == SAMPLE


@pytest.mark.parametrize(
    "bad,reason",
    [
        ("FRAME_CLASS", "no comma"),
        ("FRAME_CLASS,notanumber", "non-numeric"),
        ("1CLASS,1", "bad name"),
        ("A,1\nA,2", "duplicate"),
        ("# only comments\n", "no parameters"),
    ],
)
def test_corrupt_files_are_rejected_not_skipped(bad, reason):
    with pytest.raises(pb.BackupError):
        pb.parse(bad)


def test_one_corrupt_line_among_good_ones_is_rejected():
    """The dangerous case is not a file of pure garbage -- that trips the "no
    parameters" rule -- but ONE bad line inside 831 good ones. A skip-instead-of
    -raise mutant passed every other test, and would have loaded a backup that
    silently lost a parameter."""
    text = "FRAME_CLASS,1\nthis line is garbage\nBATT_VOLT_MULT,10.74\n"
    with pytest.raises(pb.BackupError):
        pb.parse(text)


def test_a_truncated_last_line_is_rejected():
    # a backup cut off mid-write ends with a name and no value
    with pytest.raises(pb.BackupError):
        pb.parse("FRAME_CLASS,1\nBATT_VOLT_MULT")


def test_comments_and_blank_lines_are_allowed():
    b = pb.parse("# header\n\nFRAME_CLASS,1\n# note\n")
    assert b.values == {"FRAME_CLASS": 1.0}


# ---------------------------------------------------------------- compare


def test_compare_reports_a_value_change():
    old = pb.Backup({"A": 1.0, "B": 2.0})
    new = pb.Backup({"A": 1.0, "B": 3.0})
    assert pb.compare(old, new) == {"B": (2.0, 3.0)}


def test_compare_reports_a_lost_parameter_as_None():
    old = pb.Backup({"A": 1.0, "B": 2.0})
    new = pb.Backup({"A": 1.0})
    assert pb.compare(old, new) == {"B": (2.0, None)}
    assert pb.missing(old, new) == ["B"]


def test_extra_parameters_after_a_flash_are_listed():
    assert pb.extra(pb.Backup({"A": 1.0}), pb.Backup({"A": 1.0, "Z": 9.0})) == ["Z"]


def test_restore_plan_never_invents_a_parameter():
    # a name absent from the aircraft cannot be written; it must not appear
    old = pb.Backup({"A": 1.0, "GONE": 5.0})
    new = pb.Backup({"A": 2.0})
    assert pb.restore_plan(old, new) == [("A", 1.0)]


def test_restore_plan_is_empty_when_already_equal():
    b = pb.Backup({"A": 1.0})
    assert pb.restore_plan(b, pb.Backup({"A": 1.0})) == []


# ---------------------------------------------------------------- completeness


def test_complete_when_count_reaches_announced():
    ok, why = pio.completeness({f"P{i}": 0.0 for i in range(831)}, 831)
    assert ok
    assert "831 of 831" in why


def test_short_download_is_reported_short_with_the_number():
    # the real observed case: 830 delivered of 831 recorded
    ok, why = pio.completeness({f"P{i}": 0.0 for i in range(830)}, 831)
    assert not ok
    assert "1 SHORT" in why
    assert "incomplete" in why


def test_no_announced_count_is_not_success():
    ok, why = pio.completeness({"A": 1.0}, 0)
    assert not ok
    assert "never announced" in why


# ---------------------------------------------------------------- fake link


class FakeMessages:
    """Just enough of pymavlink's mav.* to drive the I/O functions."""

    def __init__(self, link):
        self.link = link

    def param_request_list_send(self, *a):
        self.link.pending_list = True

    def param_request_read_send(self, sysid, comp, name, idx):
        self.link.requested.append(name.decode().rstrip("\x00"))

    def param_set_send(self, sysid, comp, name, value, ptype):
        key = name.decode().rstrip("\x00")
        self.link.written[key] = float(value)
        if self.link.honours_int32:
            self.link.stored[key] = float(value)


class FakeParamValue:
    def __init__(self, name, value, count):
        self.param_id = name
        self.param_value = value
        self.param_count = count

    def get_type(self):
        return "PARAM_VALUE"


class FakeLink:
    """A link whose aircraft has `stored` parameters and announces `announced`.

    It honours INT32 writes only if `honours_int32`, so the read-back requirement
    can be exercised: a write that does not take effect must show up.
    """

    def __init__(self, stored, announced=None, honours_int32=True):
        self.stored = dict(stored)
        self.announced = announced if announced is not None else len(stored)
        self.honours_int32 = honours_int32
        self.target_system = 1
        self.target_component = 1
        self.mav = FakeMessages(self)
        self.pending_list = False
        self.requested = []
        self.written = {}
        self._outbox = []

    def recv_match(self, type=None, blocking=False, timeout=None):
        if self.pending_list:
            self.pending_list = False
            names = list(self.stored)
            self._outbox.extend(FakeParamValue(n, self.stored[n], self.announced) for n in names)
        if self._outbox:
            return self._outbox.pop(0)
        if self.requested:
            name = self.requested.pop(0)
            if name in self.stored:
                return FakeParamValue(name, self.stored[name], self.announced)
        return None


def test_requests_go_to_the_autopilot_component_not_the_heartbeat_source():
    """The heartbeat can arrive from component 0; parameters live on component
    1. Addressing component 0 makes a live link return zero parameters -- the
     2026-12-23 'aircraft announced 0' case."""
    link = FakeLink({"A": 1.0})
    link.target_component = 0  # heartbeat from comp 0
    link.mav.got = []
    orig = link.mav.param_request_list_send

    def record(sysid, compid):
        link.mav.got.append((sysid, compid))
        orig(sysid, compid)

    link.mav.param_request_list_send = record
    values, _ = pio.dump_all(link, timeout_s=2)
    assert link.mav.got == [(1, pio.AUTOPILOT_COMPONENT)]
    assert values == {"A": 1.0}


def test_reads_go_to_the_autopilot_component():
    link = FakeLink({"A": 7.0})
    link.target_component = 0
    assert pio.request_one(link, "A") == 7.0


def test_dump_all_reads_everything_and_the_count():
    link = FakeLink({f"P{i}": float(i) for i in range(5)})
    values, announced = pio.dump_all(link, timeout_s=2)
    assert len(values) == 5
    assert announced == 5


def test_dump_all_announces_the_gap_when_it_delivers_fewer():
    stored = {f"P{i}": float(i) for i in range(5)}
    link = FakeLink(stored, announced=6)  # aircraft says 6, only 5 exist to send
    values, announced = pio.dump_all(link, timeout_s=1)
    ok, why = pio.completeness(values, announced)
    assert not ok
    assert "1 SHORT" in why


def test_repeated_dumps_merge_until_the_announced_count(monkeypatch):
    """A contended link drops frames: one run got 826 of 831, the next got 1.
    The union across passes is what makes the backup whole."""
    full = {f"P{i}": float(i) for i in range(6)}
    runs = [
        ({f"P{i}": float(i) for i in range(3)}, 6),  # first pass: 3 of 6
        ({f"P{i}": float(i) for i in range(3, 6)}, 6),  # second: the other 3
    ]
    calls = {"n": 0}

    def fake_dump(m, timeout_s=None):
        r = runs[min(calls["n"], len(runs) - 1)]
        calls["n"] += 1
        return dict(r[0]), r[1]

    monkeypatch.setattr(pio, "dump_all", fake_dump)
    values, announced, counts = pio.dump_until_complete(object(), passes=3)
    assert announced == 6
    assert values == full
    assert counts == [3, 3]


def test_dump_until_complete_stops_after_the_pass_budget():
    class Dead:
        target_system = 1
        target_component = 1

        class mav:
            @staticmethod
            def param_request_list_send(*a):
                pass

        @staticmethod
        def recv_match(*a, **k):
            return None

    values, announced, counts = pio.dump_until_complete(Dead(), passes=2, timeout_s=0.01)
    assert values == {}
    assert len(counts) == 2  # gave up, did not loop forever


def test_fill_gaps_requests_the_missing_name_individually():
    link = FakeLink({"A": 1.0, "B": 2.0})
    values = {"A": 1.0}  # B was dropped from the list dump
    still = pio.fill_gaps(link, values, ["A", "B"])
    assert still == []
    assert values["B"] == 2.0


def test_fill_gaps_reports_a_name_the_aircraft_does_not_have():
    link = FakeLink({"A": 1.0})
    values = {}
    still = pio.fill_gaps(link, values, ["A", "NOT_THERE"])
    assert still == ["NOT_THERE"]


def test_restore_reads_back_and_passes_when_writes_take():
    backup = pb.Backup({"A": 1.0, "B": 2.0})
    link = FakeLink({"A": 0.0, "B": 2.0})
    rep = pio.restore_with_readback(link, backup)
    assert rep["ok"] is True
    assert rep["written"] == 1  # only A differed
    assert link.stored["A"] == 1.0


def test_restore_fails_when_the_write_does_not_take():
    # the REAL32 trap: the board ignores the write, so read-back differs
    backup = pb.Backup({"A": 1.0})
    link = FakeLink({"A": 0.0}, honours_int32=False)

    def ignore_write(*args):
        pass  # silently does nothing, as this firmware does for REAL32

    link.mav.param_set_send = ignore_write
    rep = pio.restore_with_readback(link, backup)
    assert rep["ok"] is False
    assert rep["failed_readback"] == [("A", 1.0, 0.0)]


def test_restore_dry_run_writes_nothing():
    backup = pb.Backup({"A": 1.0})
    link = FakeLink({"A": 0.0})
    rep = pio.restore_with_readback(link, backup, dry_run=True)
    assert rep["dry_run"] is True
    assert link.stored["A"] == 0.0


# ------------------------------------------------- absent-in-4.8 report


def test_the_absent_report_matches_the_two_backups():
    """params/ABSENT_IN_4.8.txt is a measurement derived from the aircraft
    backup and the SITL dump. If either is replaced without regenerating the
    report, the report describes a different aircraft -- so the count must
    agree with what the two files actually differ by."""

    root = Path(__file__).resolve().parent.parent
    report = root / "params" / "ABSENT_IN_4.8.txt"
    have = root / "params" / "arducopter_3.6.12_pre_flash_usb.parm"
    newer = root / "params" / "sitl_arducopter_4.8.0_defaults.parm"
    if not (report.exists() and have.exists() and newer.exists()):
        pytest.skip("the absent report or its sources are not present")
    listed = 0
    for line in report.read_text().splitlines():
        if line.startswith("#") or not line.strip():
            continue
        listed += len(line.split(":", 1)[1].split())
    a = pb.parse(have.read_text())
    b = pb.parse(newer.read_text())
    assert listed == len(pb.missing(a, b)), (
        f"ABSENT_IN_4.8.txt lists {listed} names, the backups differ by "
        f"{len(pb.missing(a, b))} -- regenerate the report"
    )


def test_arming_check_is_among_the_parameters_a_flash_would_drop():
    """The single most consequential name in the absent list. If a future
    firmware adds ARMING_CHECK back, this test tells us the plan changed."""
    root = Path(__file__).resolve().parent.parent
    report = root / "params" / "ABSENT_IN_4.8.txt"
    if not report.exists():
        pytest.skip("no absent report present")
    assert "ARMING_CHECK" in report.read_text(), (
        "ARMING_CHECK is no longer in the absent list; a flash would no longer "
        "lose the all-checks-on setting, and the record should say so"
    )
