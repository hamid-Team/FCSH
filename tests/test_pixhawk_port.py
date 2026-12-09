"""code/pixhawk_port.py -- resolve the autopilot by identity, not by number.

Observed on the bench 2026-12-09: the Pixhawk was /dev/ttyACM0 all session,
then after a re-plug the Pico took ACM0 and the Pixhawk became ACM1. Every
script that hard-coded ACM0 was then talking to the wrong device, or to none.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "code"))

import pixhawk_port  # noqa: E402


def test_by_id_is_preferred_over_the_numbered_port(monkeypatch):
    monkeypatch.setattr(
        pixhawk_port,
        "by_id_candidates",
        lambda: ["/dev/serial/by-id/usb-ArduPilot_Pixhawk1_X-if00"],
    )
    monkeypatch.setattr(
        pixhawk_port, "numbered_candidates", lambda: ["/dev/ttyACM0", "/dev/ttyACM1"]
    )
    assert pixhawk_port.autopilot_port() == ("/dev/serial/by-id/usb-ArduPilot_Pixhawk1_X-if00")


def test_two_acm_devices_without_by_id_is_ambiguous_not_a_guess(monkeypatch):
    """Never pick between the Pico and the Pixhawk by number."""
    monkeypatch.setattr(pixhawk_port, "by_id_candidates", lambda: [])
    monkeypatch.setattr(
        pixhawk_port, "numbered_candidates", lambda: ["/dev/ttyACM0", "/dev/ttyACM1"]
    )
    assert pixhawk_port.autopilot_port() is None
    assert "ambiguous" in pixhawk_port.describe()


def test_single_acm_device_is_used_when_by_id_is_absent(monkeypatch):
    monkeypatch.setattr(pixhawk_port, "by_id_candidates", lambda: [])
    monkeypatch.setattr(pixhawk_port, "numbered_candidates", lambda: ["/dev/ttyACM0"])
    assert pixhawk_port.autopilot_port() == "/dev/ttyACM0"


def test_explicit_preference_wins(monkeypatch, tmp_path):
    real = tmp_path / "port"
    real.write_text("")
    monkeypatch.setattr(
        pixhawk_port, "by_id_candidates", lambda: ["/dev/serial/by-id/usb-ArduPilot_X-if00"]
    )
    assert pixhawk_port.autopilot_port(str(real)) == str(real)


def test_missing_preference_falls_through(monkeypatch):
    monkeypatch.setattr(
        pixhawk_port, "by_id_candidates", lambda: ["/dev/serial/by-id/usb-ArduPilot_X-if00"]
    )
    monkeypatch.setattr(pixhawk_port, "numbered_candidates", lambda: [])
    assert pixhawk_port.autopilot_port("/nonexistent/port") == (
        "/dev/serial/by-id/usb-ArduPilot_X-if00"
    )


def test_no_devices_reports_nothing_found(monkeypatch):
    monkeypatch.setattr(pixhawk_port, "by_id_candidates", lambda: [])
    monkeypatch.setattr(pixhawk_port, "numbered_candidates", lambda: [])
    assert pixhawk_port.autopilot_port() is None
    assert "no candidate" in pixhawk_port.describe()


def test_scripts_no_longer_hard_code_the_port_number():
    """The four tools must resolve by identity; a literal default is the bug."""
    for name in (
        "motor_test.py",
        "pixhawk_mrac_signature.py",
        "pixhawk_panel_signature.py",
        "pico_law_watch.py",
    ):
        src = (ROOT / "code" / name).read_text()
        assert 'default="/dev/ttyACM0"' not in src, f"{name} still defaults to a numbered port"
