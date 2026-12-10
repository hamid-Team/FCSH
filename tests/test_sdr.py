"""Tests for code/sdr/ -- spectrum sweep, aerial-UE bench, MAPE-K manager.

Each of these modules is designed to print SKIP rather than a fabricated
number when its target is absent. These tests check both halves of that
promise: the selftest logic works, and the SKIP path really skips.

Run:  pytest tests/test_sdr.py -v
"""

import csv
import io
import sys
from pathlib import Path

import pytest

SDR = Path(__file__).resolve().parent.parent / "code" / "sdr"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "code"))
sys.path.insert(0, str(SDR))

import band3_sweep  # noqa: E402
import aerial_ue_bench  # noqa: E402
import link_manager as lm  # noqa: E402


# ---------------------------------------------------------------------------
# band3_sweep -- the spectrum tool
# ---------------------------------------------------------------------------


def test_selftest_peak_is_the_configured_cell(tmp_path, capsys):
    out = tmp_path / "selftest.csv"
    band3_sweep.main(["--selftest", "--out", str(out)])
    text = capsys.readouterr().out
    assert "1805.000 MHz" in text
    assert out.exists()


def test_selftest_rows_are_marked_synthetic(tmp_path):
    out = tmp_path / "selftest.csv"
    band3_sweep.selftest(out)
    with open(out) as fh:
        rows = list(csv.DictReader(fh))
    assert rows, "selftest wrote no rows"
    assert all(r["source"] == "synthetic" for r in rows), (
        "a synthetic trace must be labelled as such"
    )


def test_summarise_finds_the_right_bin(tmp_path):
    out = tmp_path / "t.csv"
    band3_sweep.selftest(out)
    hz, db = band3_sweep.summarise(out)
    # The synthetic peak is at EARFCN 1200, 1805 MHz, at -60 dB.
    assert hz == pytest.approx(1805_000_000, abs=2e6)
    assert db == pytest.approx(-60.0, abs=1.0)


def test_skip_when_no_radio(monkeypatch, capsys):
    monkeypatch.setattr(band3_sweep, "radio_is_present", lambda backend: False)
    rc = band3_sweep.main(["--backend", "hackrf", "--minutes", "0.01"])
    text = capsys.readouterr().out
    assert rc == 0, "a missing radio is a SKIP, not a failure"
    assert text.startswith("SKIP")


def test_band_bounds_match_appendix_e():
    # The thesis configures EARFCN 1200 = 1805.0 MHz; the sweep must cover it.
    assert band3_sweep.BAND3_START_HZ <= 1805_000_000 <= band3_sweep.BAND3_STOP_HZ


# ---------------------------------------------------------------------------
# aerial_ue_bench -- the LTE characterisation
# ---------------------------------------------------------------------------


def test_skips_when_interface_absent(monkeypatch, capsys):
    monkeypatch.setattr(aerial_ue_bench, "iface_has_address", lambda i: False)
    rc = aerial_ue_bench.main(["--iface", "ppp0"])
    text = capsys.readouterr().out
    assert rc == 0
    assert text.startswith("SKIP")


def test_loopback_detection_returns_a_bool():
    # Whether lo carries an address depends on the host (a bare container may
    # not run `ip` at all), so the guarantee under test is the contract: the
    # function returns a bool and never raises.
    result = aerial_ue_bench.iface_has_address("lo")
    assert isinstance(result, bool)


def test_nonexistent_interface_is_rejected():
    assert aerial_ue_bench.iface_has_address("definitely_not_an_iface") is False


# ---------------------------------------------------------------------------
# link_manager -- the MAPE-K manager
# ---------------------------------------------------------------------------


def _measure(link, role, up, rtt=None, err=None):
    return {"link": link, "role": role, "up": up, "rtt_ms": rtt, "err": err}


def _decide(measures, policy=None):
    policy = policy or lm.load_policy(None)
    scored = [dict(m, score=lm.analyse(m, policy)) for m in measures]
    return lm.plan(scored, policy)


def test_all_up_prefers_the_control_link():
    plan = _decide(
        [
            _measure("sik", "control", True, 20),
            _measure("lte", "transport", True, 40),
            _measure("openhd", "video", True),
        ]
    )
    assert plan["active"] == "sik"
    assert plan["control_allowed"] is True


def test_lte_never_takes_the_control_role():
    """The thesis's position, enforced structurally: LTE is a transport."""
    plan = _decide(
        [
            _measure("sik", "control", False, err="no device"),
            _measure("lte", "transport", True, 34.7),
            _measure("openhd", "video", True),
        ]
    )
    assert plan["active"] == "lte"
    assert plan["control_allowed"] is False, "LTE must not be allowed to fly the loop"


def test_no_link_up_holds_last_good():
    plan = _decide(
        [
            _measure("sik", "control", False, err=""),
            _measure("lte", "transport", False, err=""),
            _measure("openhd", "video", False, err=""),
        ]
    )
    assert plan["active"] is None
    assert plan["control_allowed"] is False


def test_score_rises_as_rtt_falls():
    policy = lm.load_policy(None)
    slow = lm.analyse(_measure("lte", "transport", True, 90), policy)
    fast = lm.analyse(_measure("lte", "transport", True, 10), policy)
    assert fast > slow


def test_down_link_scores_zero():
    policy = lm.load_policy(None)
    assert lm.analyse(_measure("sik", "control", False), policy) == 0.0


def test_manager_kind_states_it_is_not_a_ric():
    assert "NOT a 3GPP near-RT RIC" in lm.MANAGER_KIND
    assert "E2" in lm.MANAGER_KIND


def test_manager_survives_a_missing_ip_command(monkeypatch):
    """A minimal container has no `ip` binary. The manager must report the
    link as down, not crash with FileNotFoundError."""
    import subprocess

    def no_such_binary(*args, **kwargs):
        raise FileNotFoundError(2, "No such file or directory", "ip")

    monkeypatch.setattr(lm.subprocess, "run", no_such_binary)
    policy = lm.load_policy(None)
    for link, role in (("lte", "transport"), ("openhd", "video")):
        m = lm.monitor_link(link, {"role": role})
        assert m["up"] is False
        assert m["err"], "a failed probe must record why"


def test_full_decision_survives_a_missing_ip_command(monkeypatch, tmp_path):
    """The end-to-end run must still write a row when nothing is probeable."""
    def no_such_binary(*args, **kwargs):
        raise FileNotFoundError(2, "No such file or directory", "ip")

    monkeypatch.setattr(lm.subprocess, "run", no_such_binary)
    # The point is the missing `ip` binary, not the absence of radios. On a
    # bench with a SiK plugged in, lm correctly selects it, and an earlier
    # version of this test failed for that reason alone. Pin the device probe
    # so the test measures what it claims to.
    monkeypatch.setattr(lm.os.path, "exists", lambda p: False)
    log = tmp_path / "m.csv"
    row = lm.run_once(lm.load_policy(None), str(log))
    assert row["active"] is None
    assert log.exists() and log.read_text().strip()


# ---------------------------------------------------------------------------
# pixhawk_panel_signature -- the tool's own logic, on captured data
# ---------------------------------------------------------------------------


def test_panel_classifier_accepts_rotating_items_together():
    """CMP0: and Mode: are cases 1 and 2 of ONE rotating panel, not evidence
    of two different builds. An earlier version of the classifier treated them
    as mutually exclusive and reported 'inconsistent' on a healthy aircraft.
    """
    import pixhawk_panel_signature as ps

    result = {
        "counts": {"A:R=": 36, "CMP0:": 3, "Gp:": 2, "Mode:": 3},
        "decisive": {"A:R=": 36},
        "rotating": {"Gp:": 2, "CMP0:": 3, "Mode:": 3},
    }
    verdict, _ = ps.classify(result)
    assert verdict == "running", "rotating items together must not be 'inconsistent'"


def test_panel_classifier_requires_the_1hz_line():
    """Without A:R= the userhooks are compiled out, however many rotating
    items happen to be seen."""
    import pixhawk_panel_signature as ps

    silent = {
        "counts": {"CMP0:": 2},
        "decisive": {"A:R=": 0},
        "rotating": {"Gp:": 0, "CMP0:": 2, "Mode:": 0},
    }
    assert ps.classify(silent)[0] == "silent"

    absent = {
        "counts": {},
        "decisive": {"A:R=": 0},
        "rotating": {"Gp:": 0, "CMP0:": 0, "Mode:": 0},
    }
    assert ps.classify(absent)[0] == "absent"


# ---------------------------------------------------------------------------
# pixhawk_mrac_signature -- the MRAC shadow controller's verifier
# ---------------------------------------------------------------------------


def test_mrac_signature_absent_when_no_law_lines():
    """The panel's A:R= line proves the hooks are compiled in. It says nothing
    about the shadow step, which must be reported as absent."""
    import pixhawk_mrac_signature as ms

    res = ms.analyse(["A:R=0.01 P=0.00 Y=0.00 EKF=1", "M:arm=0 spool=1"])
    assert res["law_lines"] == 0
    assert not res["advancing"]


def test_mrac_signature_requires_the_step_counter_to_advance():
    """A law line that appears but never advances means the fast loop is not
    calling it: linked but not running, the c25 failure in a new form."""
    import pixhawk_mrac_signature as ms

    stalled = ms.analyse([
        "MRAC:u=0.1 e=0.01 tx=0.0 tr=1.0",
        "MRAC:cmd=0 rate=0.0 n=400 bad=0",
    ])
    assert stalled["law_lines"] == 1
    assert not stalled["advancing"], "one sample cannot show advancement"

    running = ms.analyse([
        "MRAC:u=0.1 e=0.01 tx=0.0 tr=1.0",
        "MRAC:cmd=0 rate=0.0 n=400 bad=0",
        "MRAC:u=0.2 e=0.02 tx=0.0 tr=1.0",
        "MRAC:cmd=0 rate=0.0 n=800 bad=0",
    ])
    assert running["advancing"]
    assert (running["step_first"], running["step_last"]) == (400, 800)


# ---------------------------------------------------------------------------
# pixhawk_mrac_signature -- capture, vehicle identification, exit codes
# ---------------------------------------------------------------------------


def _sig():
    import pixhawk_mrac_signature as ms
    return ms


class _Msg:
    def __init__(self, kind, text=None):
        self._kind = kind
        self.text = text

    def get_type(self):
        return self._kind


class _FakeMaster:
    """Feeds a scripted sequence, then reports empty."""

    def __init__(self, messages):
        self.messages = list(messages)
        self.target_system = 1
        self.target_component = 1

    def recv_match(self, type=None, blocking=True, timeout=None):
        for i, m in enumerate(self.messages):
            if type is None or m.get_type() == type:
                return self.messages.pop(i)
        return None

    def close(self):
        pass


def test_capture_collects_statustext_only():
    """The board packed text in with other messages, so capture must drain
    everything and filter -- asking only for STATUSTEXT returned nothing."""
    ms = _sig()
    master = _FakeMaster([
        _Msg("HEARTBEAT"),
        _Msg("STATUSTEXT", "MRAC:u=1.0"),
        _Msg("RC_CHANNELS"),
        _Msg("STATUSTEXT", "A:R=0.0"),
    ])
    # a zero-length window still yields whatever is queued in one pass
    out = ms.capture(master, 0.05)
    assert "A:R=0.0" in out


def test_wait_vehicle_ignores_the_picos_heartbeat():
    """The Pico forwards ONBOARD_CONTROLLER as sysid 1; only type 2 is the
    vehicle."""
    ms = _sig()
    pico = _Msg("HEARTBEAT")
    pico.type = 18
    vehicle = _Msg("HEARTBEAT")
    vehicle.type = 2
    assert ms._wait_vehicle(_FakeMaster([pico, vehicle]), timeout=1) is vehicle


def test_wait_vehicle_returns_none_when_absent():
    ms = _sig()
    assert ms._wait_vehicle(_FakeMaster([]), timeout=0.1) is None


def test_main_exits_1_without_a_vehicle(monkeypatch):
    ms = _sig()
    monkeypatch.setattr(ms, "_open", lambda *a, **k: _FakeMaster([]))
    assert ms.main(["--seconds", "0.1", "--device", "/dev/null"]) == 1


def test_main_exits_2_when_the_law_is_absent(monkeypatch):
    ms = _sig()
    vehicle = _Msg("HEARTBEAT")
    vehicle.type = 2
    monkeypatch.setattr(ms, "_open", lambda *a, **k: _FakeMaster([vehicle]))
    monkeypatch.setattr(ms, "capture", lambda m, s: ["A:R=0.0", "M:arm=0 spool=1"])
    assert ms.main(["--seconds", "0.1", "--device", "/dev/null"]) == 2


def test_main_exits_0_when_steps_advance(monkeypatch):
    ms = _sig()
    vehicle = _Msg("HEARTBEAT")
    vehicle.type = 2
    lines = [
        "MRAC:u=0.1 e=0.0 tx=0.0 tr=1.0", "MRAC:cmd=0 rate=0.0 n=400 bad=0",
        "MRAC:u=0.2 e=0.0 tx=0.0 tr=1.0", "MRAC:cmd=0 rate=0.0 n=800 bad=0",
    ]
    monkeypatch.setattr(ms, "_open", lambda *a, **k: _FakeMaster([vehicle]))
    monkeypatch.setattr(ms, "capture", lambda m, s: lines)
    assert ms.main(["--seconds", "0.1", "--device", "/dev/null"]) == 0


# ---------------------------------------------------------------------------
# replay on real data -- the gap this session closed
# ---------------------------------------------------------------------------

import gzip as _gzip

_FIXTURE = Path(__file__).resolve().parent.parent / "data" / "replay" / "replay309.txt.gz"


@pytest.fixture
def replay_file(tmp_path):
    """Unpack the committed 10 s window of real GYR2 into a temp file.

    It lives compressed in the repo (30 kB) because a parity test that always
    skips proves nothing. The full 1.3 GB source log does not, and is not
    needed: this window is real motion from Pixhawk log 00000309.
    """
    if not _FIXTURE.exists():
        pytest.skip(f"no replay fixture at {_FIXTURE}")
    out = tmp_path / "replay.txt"
    out.write_bytes(_gzip.decompress(_FIXTURE.read_bytes()))
    return out


def test_replay_fixture_is_real_gyr2_motion(replay_file):
    """Guard the fixture itself: if it were all zeros the parity test below
    would pass on nothing."""
    vals = []
    for line in replay_file.read_text().splitlines():
        if line.startswith("#") or not line.strip():
            continue
        vals.append(float(line.split()[1]))
    assert len(vals) > 3000, f"only {len(vals)} samples"
    assert max(abs(v) for v in vals) > 0.01, "fixture has no motion"


def test_mrac_replay_matches_reference_on_real_data(replay_file):
    """Bit-identical Pico vs reference on a real Pixhawk log.

    This is the result the project listed as never produced: the Pico's law had
    only ever been checked against synthetic input.
    """
    import subprocess

    root = Path(__file__).resolve().parent.parent
    proc = subprocess.run(
        ["bash", str(root / "code" / "run_mrac_replay.sh"), str(replay_file)],
        capture_output=True, text=True, timeout=300,
    )
    out = proc.stdout
    assert proc.returncode == 0, out[-3000:]
    assert "PASS" in out, out[-3000:]
    for state in ("u", "theta_x", "theta_r", "xm"):
        assert f"max |{state}|" in out
    # The law must actually adapt on this window, or "bit-identical" is the
    # identity of two zeros.
    assert "theta_x range" in out
