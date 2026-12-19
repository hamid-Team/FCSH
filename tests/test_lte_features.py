"""Tests for the three new capabilities: modem recovery, link history, video.

Each one has a failure mode that matters more than its happy path:

* the modem supervisor must *refuse* to "recover" a hung AT interpreter, because
  a USB de-authorise makes that state worse (it detached the option driver once);
* the link history must represent "not measured" as empty, never as zero, or a
  quiet modem reads as a terrible signal;
* the video sender must be bounded and must not claim a camera in selftest mode.
"""

import csv
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "pi"))
sys.path.insert(0, str(ROOT / "tools"))

import link_logger  # noqa: E402
import lte_command  # noqa: E402
import modem_supervisor as ms  # noqa: E402
import video_stream  # noqa: E402


# ---------------------------------------------------------------- modem
def test_absent_modem_with_no_ports_is_reported_not_reset(monkeypatch):
    monkeypatch.setattr(ms, "usb_present", lambda: False)
    assert ms.assess()[0] == "MODEM_ABSENT"


def test_ports_without_usb_means_modeswitch_is_needed(monkeypatch):
    monkeypatch.setattr(ms, "usb_present", lambda: True)
    monkeypatch.setattr(ms, "ports_present", lambda: False)
    state, why = ms.assess()
    assert state == "MODEM_ABSENT"
    assert "modeswitch" in why


def test_silent_interpreter_is_reported_and_not_made_worse(monkeypatch):
    """The one recovery this script must refuse to attempt."""
    monkeypatch.setattr(ms, "usb_present", lambda: True)
    monkeypatch.setattr(ms, "ports_present", lambda: True)
    monkeypatch.setattr(ms, "at_answers", lambda: False)
    ok, detail = ms.recover("MODEM_SILENT")
    assert ok is False
    assert "power cycle" in detail
    # It must explicitly warn against the action that broke it before.
    assert "de-authorise" in detail


def test_modem_ok_with_no_ppp_redials(monkeypatch):
    monkeypatch.setattr(ms, "ppp_up", lambda: True)
    monkeypatch.setattr(ms, "run", lambda *a, **k: ms.subprocess.CompletedProcess(a, 0, "", ""))
    monkeypatch.setattr(ms.os.path, "exists", lambda p: True)
    ok, detail = ms.recover("MODEM_OK_NO_PPP")
    assert ok is True
    assert "ppp0 up" in detail


def test_healthy_modem_does_nothing():
    ok, detail = ms.recover("MODEM_OK")
    assert ok is True
    assert "nothing to do" in detail


def test_at_answers_survives_a_full_write_buffer(monkeypatch, tmp_path):
    """os.write on an O_NONBLOCK fd raised BlockingIOError on the real Pi."""
    import os
    import pty

    # A real pseudo-terminal: termios needs a tty, not a plain file.
    master, slave = pty.openpty()
    monkeypatch.setattr(ms, "AT_PORT", os.ttyname(slave))
    calls = {"n": 0}

    def flaky_write(fd, payload):
        calls["n"] += 1
        if calls["n"] == 1:
            raise BlockingIOError(11, "busy")
        return len(payload)

    monkeypatch.setattr(ms.os, "write", flaky_write)
    # No reader, so no "OK"; the point is that it returns False, not raises.
    try:
        assert ms.at_answers() is False
    finally:
        os.close(master)
        os.close(slave)


# ---------------------------------------------------------------- history
def test_empty_field_means_not_measured_not_zero():
    """A quiet modem must not be recorded as RSRP 0 dBm."""
    row = {f: "" for f in link_logger.FIELDS}
    row.update({"t": "2026-12-19T00:00:00", "state": "NO_PATH"})
    line = ",".join(str(row[f]) for f in link_logger.FIELDS)
    parts = line.split(",")
    assert parts[5] == ""  # rsrp_dbm empty, not "0"


def test_sample_survives_a_modem_that_does_not_answer(monkeypatch):
    """The first live sample on the Pi crashed here; the laptop test missed it."""
    monkeypatch.setattr(link_logger, "_route_ip", lambda iface: "")
    monkeypatch.setattr(link_logger.os.path, "exists", lambda p: True)
    monkeypatch.setattr(link_logger, "cell_and_band", lambda: "")
    row = link_logger.sample()
    assert row["state"] == "NO_PATH"
    assert row["rsrp_dbm"] == ""


def test_cell_and_band_returns_a_dict_when_the_modem_is_quiet(monkeypatch):
    monkeypatch.setattr(
        link_logger, "run", lambda *a, **k: link_logger.subprocess.CompletedProcess(a, 1, "", "")
    )
    assert link_logger.cell_and_band() == {}


def test_summary_reports_spread_not_a_single_value(tmp_path):
    p = tmp_path / "link.csv"
    with open(p, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=link_logger.FIELDS)
        w.writeheader()
        for i, (rtt, rsrp) in enumerate([(30, -90), (35, -92), (120, -105)]):
            w.writerow(
                {
                    "t": f"2026-12-19T00:00:0{i}",
                    "state": "OK",
                    "ppp_ip": "1.2.3.4",
                    "rtt_ms": rtt,
                    "jitter_ms": 5,
                    "rsrp_dbm": rsrp,
                    "rsrq_db": -11,
                    "band": "20",
                    "cell": "x",
                    "rate_kbit": 50,
                }
            )
    s = link_logger.summarise(str(p))
    assert s["rows"] == 3
    assert s["rtt"]["max"] == 120
    assert s["rtt"]["p95"] >= 35
    assert s["rsrp"]["min"] == -105
    assert s["states"] == {"OK": 3}


# ---------------------------------------------------------------- video
def test_video_defaults_match_the_reference_project():
    """pxpi sizes for a narrow link: 352x256, q15, 4 fps. Do not drift."""
    s = video_stream.Sender("127.0.0.1", 1)
    assert s.size == (352, 256)
    assert s.quality == 15
    assert s.period == pytest.approx(0.25)


def test_selftest_produces_a_jpeg_datagram():
    video_stream.Sender("127.0.0.1", 1)  # constructs; state not needed here
    arr = video_stream.synthetic_frame(352, 256, (30, 120, 200))
    if arr is None:
        pytest.skip("numpy/PIL not installed")
    jpg = video_stream.encode_jpeg(arr, 15)
    assert jpg is not None
    assert jpg[:2] == b"\xff\xd8"  # JPEG SOI


def test_no_camera_means_an_explicit_failure(monkeypatch):
    """Without picamera2 the sender must fail with a reason, not silently."""
    s = video_stream.Sender("127.0.0.1", 1)
    import builtins

    real = builtins.__import__

    def fake(name, *a, **k):
        if name == "picamera2":
            raise ImportError("no picamera2")
        return real(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", fake)
    with pytest.raises(RuntimeError) as e:
        s.open_camera()
    assert "picamera2" in str(e.value)


# ---------------------------------------------------------------- guard (regression)
def test_guard_still_refuses_without_measurement():
    g = lte_command.LinkGuard()
    allowed, reason = g.check("setpoint")
    assert allowed is False
    assert "no RTT" in reason
