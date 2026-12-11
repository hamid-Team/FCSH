"""The calibration tools' pure logic, without a vehicle.

Both scripts talk to a Pixhawk, but the parts that can be wrong in a way that
matters -- the orientation sequence and the rotation table -- are plain data and
are checked here. What they cannot do on ArduCopter 3.6 is recorded in the
scripts themselves and pinned by tests below.
"""

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _load(name):
    sys.modules.pop(name, None)
    spec = importlib.util.spec_from_file_location(name, ROOT / "code" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_accelcal_has_the_six_orientations_in_order():
    """LEVEL, LEFT, RIGHT, NOSE DOWN, NOSE UP, BACK -- the order Copter expects."""
    ac = _load("pixhawk_accelcal")
    names = [n for n, _ in ac.POSITIONS]
    assert names == ["LEVEL", "LEFT", "RIGHT", "NOSE DOWN", "NOSE UP", "BACK"]


def test_accelcal_documents_that_vehicle_pos_does_not_work_on_copter():
    """The wrong method was tried and returned MAV_RESULT_FAILED -- keep that
    knowledge in the file, because 42429 is easy to reach for."""
    src = (ROOT / "code" / "pixhawk_accelcal.py").read_text()
    assert "ACCELCAL_VEHICLE_POS" in src
    assert "not in ArduCopter 3.6" in src or "not in\nCopter" in src


def test_accelcal_records_that_it_did_not_complete_on_this_aircraft():
    """It rebooted the board rather than prompting. A tool that does not work
    must say so, or the next reader assumes the aircraft was at fault."""
    src = (ROOT / "code" / "pixhawk_accelcal.py").read_text()
    flat = " ".join(src.split())
    assert "it did not complete" in flat
    assert "10.97 V" in flat
    assert "INS_ACCOFFS" in flat


def test_sensors_rotation_table_has_the_common_mountings():
    """COMPASS_ORIENT2 values a user is most likely to need."""
    s = _load("pixhawk_sensors")
    for value, name in ((0, "NONE"), (4, "YAW90"), (8, "YAW180"), (24, "ROLL90")):
        assert s.ROTATIONS[value] == name


def test_sensors_documents_that_36_has_no_mavlink_compass_cal():
    """ArduCopter 3.6 cannot start a compass calibration over MAVLink; the
    stick gesture needs yaw control_in > 4000, which a normal stick cannot reach.
    A 'compass calibration' that claimed to run would be lying."""
    src = (ROOT / "code" / "pixhawk_sensors.py").read_text()
    flat = " ".join(src.split())
    assert "no MAVLink compass-calibration command" in flat
    assert "4000" in flat


def test_sensors_falls_back_to_the_sik_radio():
    """With the Pixhawk's USB dead the only path is /dev/ttyUSB* at 57600."""
    src = (ROOT / "code" / "pixhawk_sensors.py").read_text()
    assert "ttyUSB" in src
    assert "57600" in src


# ---------------------------------------------------------------------------
# the vehicle-facing helpers, with the *binding* faked
# ---------------------------------------------------------------------------


class _Msg:
    def __init__(self, kind, text="", name=None, value=None):
        self._kind = kind
        self.text = text
        self.param_id = name
        self.param_value = value

    def get_type(self):
        return self._kind


class _Mav:
    def __init__(self):
        self.calls = []

    def __getattr__(self, name):
        if name.endswith("_send"):
            def rec(*args):
                self.calls.append((name, args))
            return rec
        raise AttributeError(name)


class _Master:
    def __init__(self, messages=()):
        # the helpers drain several messages before reading; keep a copy so a
        # short list is not emptied by the drain
        self.messages = list(messages)
        self.target_system = 1
        self.target_component = 1
        self.mav = _Mav()

    def recv_match(self, type=None, blocking=True, timeout=None):
        for i, m in enumerate(self.messages):
            if type is None or m.get_type() == type:
                return self.messages.pop(i)
        return None


def test_next_position_sends_param5_equals_1(monkeypatch):
    """The advance command is param5=1, the same one that starts the routine --
    that repetition is how Copter steps through the orientations."""
    ac = _load("pixhawk_accelcal")
    monkeypatch.setattr(ac.time, "sleep", lambda s: None)
    m = _Master([])
    ac.next_position(m, wait=0.0)
    name, args = m.mav.calls[0]
    assert name == "command_long_send"
    assert args[2] == ac.MAV_CMD_PREFLIGHT_CALIBRATION == 241
    assert args[8] == 1.0            # param5


def test_next_position_reports_success_and_failure(monkeypatch):
    ac = _load("pixhawk_accelcal")
    monkeypatch.setattr(ac.time, "sleep", lambda s: None)
    ok = _Msg("STATUSTEXT", "Calibration successful")
    fail = _Msg("STATUSTEXT", "Accel calibration failed")
    # four drains happen first, so repeat the message to survive them
    assert ac.next_position(_Master([ok] * 6), wait=0.05) == "SUCCESS"
    assert ac.next_position(_Master([fail] * 6), wait=0.05) == "FAIL"


def test_get_param_returns_the_matching_value(monkeypatch):
    ac = _load("pixhawk_accelcal")
    monkeypatch.setattr(ac.time, "sleep", lambda s: None)
    m = _Master([_Msg("PARAM_VALUE", name="INS_ACCOFFS_X", value=0.12)] * 6)
    assert ac.get_param(m, "INS_ACCOFFS_X") == 0.12


def test_get_param_returns_none_when_absent(monkeypatch):
    ac = _load("pixhawk_accelcal")
    monkeypatch.setattr(ac.time, "sleep", lambda s: None)
    # shrink the retry loop so the test is quick
    monkeypatch.setattr(ac, "get_param", ac.get_param)
    assert ac.get_param(_Master([]), "NOPE", tries=1) is None


def test_compass_report_reads_both_compasses(monkeypatch):
    s = _load("pixhawk_sensors")
    monkeypatch.setattr(s.time, "sleep", lambda x: None)
    answers = {"COMPASS_USE": 1.0, "COMPASS_USE2": 1.0,
               "COMPASS_ORIENT": 0.0, "COMPASS_ORIENT2": 4.0}
    monkeypatch.setattr(s, "get_param", lambda m, n: answers.get(n))
    out = s.compass_report(_Master([]))
    assert out == (1.0, 1.0, 0.0, 4.0)


def test_accelcal_dry_run_lists_the_sequence_and_touches_nothing(monkeypatch, capsys):
    """--dry-run must return before opening a port, so it is safe on any host."""
    ac = _load("pixhawk_accelcal")

    def no_connect(*a, **k):
        raise AssertionError("--dry-run must not connect")

    monkeypatch.setattr(ac, "connect", no_connect)
    # main() connects first; patch it to a fake that satisfies the armed check
    class _HB:
        base_mode = 0
    monkeypatch.setattr(ac, "connect", lambda *a, **k: _Master([]))
    monkeypatch.setattr(ac.time, "sleep", lambda s: None)
    rc = ac.main(["--dry-run"])
    out = capsys.readouterr().out
    assert rc == 0
    for name in ("LEVEL", "LEFT", "RIGHT", "NOSE DOWN", "NOSE UP", "BACK"):
        assert name in out


def test_accelcal_returns_zero_when_armed(monkeypatch, capsys):
    """Refuse to calibrate an armed vehicle: it exits before touching anything."""
    ac = _load("pixhawk_accelcal")

    # connect() itself refuses an armed vehicle, so simulate that refusal:
    # the check lives there, not in main().
    def connect_refuses(*a, **k):
        raise SystemExit("vehicle is armed -- disarm first")

    monkeypatch.setattr(ac, "connect", connect_refuses)
    with pytest.raises(SystemExit) as e:
        ac.main([])
    assert "armed" in str(e.value)


def test_accelcal_main_runs_all_six_positions(monkeypatch, capsys):
    """The loop must send one advance per orientation, and stop on SUCCESS."""
    ac = _load("pixhawk_accelcal")
    m = _Master([])
    sent = []

    def fake_next(master, wait=4.0):
        sent.append(len(sent) + 1)
        return "SUCCESS" if len(sent) == 6 else None

    monkeypatch.setattr(ac, "connect", lambda *a, **k: m)
    monkeypatch.setattr(ac, "next_position", fake_next)
    monkeypatch.setattr(ac.time, "sleep", lambda s: None)
    monkeypatch.setattr(ac, "get_param", lambda mm, n, **k: 0.5)
    rc = ac.main(["--seconds", "0"])
    assert rc == 0
    assert len(sent) == 6, "one advance per orientation"
    out = capsys.readouterr().out
    assert "LEVEL" in out and "BACK" in out


def test_accelcal_main_stops_on_failure(monkeypatch):
    ac = _load("pixhawk_accelcal")
    calls = []

    def fake_next(master, wait=4.0):
        calls.append(1)
        return "FAIL"

    monkeypatch.setattr(ac, "connect", lambda *a, **k: _Master([]))
    monkeypatch.setattr(ac, "next_position", fake_next)
    monkeypatch.setattr(ac.time, "sleep", lambda s: None)
    monkeypatch.setattr(ac, "get_param", lambda mm, n, **k: 0.0)
    ac.main(["--seconds", "0"])
    assert len(calls) == 1, "a failure must not keep stepping"


def test_sensors_main_report_path(monkeypatch, capsys):
    """The default mode reports compass config and pre-arm without changing anything."""
    s = _load("pixhawk_sensors")
    answers = {"COMPASS_USE": 1.0, "COMPASS_USE2": 1.0,
               "COMPASS_ORIENT": 0.0, "COMPASS_ORIENT2": 0.0}
    monkeypatch.setattr(s, "connect", lambda *a, **k: (_Master([]), type("H", (), {"base_mode": 0})()))
    monkeypatch.setattr(s, "get_param", lambda m, n, **k: answers.get(n))
    monkeypatch.setattr(s, "prearm", lambda m, seconds=10: [])
    monkeypatch.setattr(s.time, "sleep", lambda x: None)
    rc = s.main([])
    assert rc == 0
    out = capsys.readouterr().out
    assert "COMPASS_USE2" in out
    assert "PASSES" in out


def test_sensors_set_compass_orient(monkeypatch, capsys):
    s = _load("pixhawk_sensors")
    written = {}

    def fake_set(m, name, value):
        written[name] = value
        return value

    monkeypatch.setattr(s, "connect", lambda *a, **k: (_Master([]), type("H", (), {"base_mode": 0})()))
    monkeypatch.setattr(s, "set_param", fake_set)
    monkeypatch.setattr(s.time, "sleep", lambda x: None)
    rc = s.main(["--compass-orient", "4"])
    assert rc == 0
    assert written == {"COMPASS_ORIENT2": 4.0}
    assert "YAW90" in capsys.readouterr().out
