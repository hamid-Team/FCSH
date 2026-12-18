"""Tests for code/serial_port_map.py -- the aircraft serial-port map.

The hardware parts (opening the SiK, reading parameters) are not testable here.
What is testable is the table itself and the verdict logic: which parameters are
written, which are only read, and that a value that does not match is a FAIL
rather than a silent pass.

Run:  pytest tests/test_serial_port_map.py -v
"""

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

CODE = Path(__file__).resolve().parent.parent / "code"
sys.path.insert(0, str(CODE))

import serial_port_map as spm  # noqa: E402


def _msg(param_id, value):
    return SimpleNamespace(param_id=param_id, param_value=value)


class FakeMav:
    """Just enough of a pymavlink connection for read_param()."""

    def __init__(self, values):
        self.values = values
        self.target_system = 1
        self.target_component = 1
        self.requested = []
        self.mav = SimpleNamespace(
            param_request_read_send=self._request,
        )

    def _request(self, sysid, compid, name, index):  # noqa: ARG002
        self.requested.append(name.decode())

    def recv_match(self, type=None, blocking=True, timeout=None):  # noqa: ARG002
        for name in reversed(self.requested):
            if name in self.values:
                return _msg(name.encode(), self.values[name])
        return None


def test_intended_map_matches_the_confirmed_plan():
    table = {name: value for name, value, _ in spm.INTENDED}
    assert table["SERIAL2_BAUD"] == 57  # SiK on TELEM 2
    assert table["SERIAL2_PROTOCOL"] == 2
    assert table["SERIAL4_BAUD"] == 115  # Pico
    assert table["SERIAL5_BAUD"] == 921  # Pi Zero 2W
    assert table["SERIAL5_PROTOCOL"] == 2


def test_gps_is_read_but_never_written():
    table = {name: value for name, value, _ in spm.INTENDED}
    assert "SERIAL3_PROTOCOL" in table
    # A wrong GPS value would break a working GPS, so this script only reports.
    assert "SERIAL3_PROTOCOL" not in spm.WRITE_SET
    assert "SERIAL3_BAUD" not in table


def test_every_written_parameter_is_in_the_intended_table():
    assert {name for name, _, _ in spm.INTENDED} >= spm.WRITE_SET


def test_pi_baud_is_the_high_rate_one_and_radio_baud_the_low():
    table = {name: value for name, value, _ in spm.INTENDED}
    # 921 = 921600, 57 = 57600. If these were swapped the link would be dead.
    assert table["SERIAL5_BAUD"] > table["SERIAL2_BAUD"]


def test_same_tolerates_rounding_but_not_a_different_rate():
    assert spm.same(921.0, 921)
    assert spm.same(57.0, 57)
    assert spm.same(921.0001, 921)
    assert not spm.same(57.0, 921)  # swapped rates are a real failure
    assert not spm.same(None, 921)  # no answer is not a pass


def test_read_param_returns_the_matching_value():
    mav = FakeMav({"SERIAL5_BAUD": 921.0})
    assert spm.read_param(mav, "SERIAL5_BAUD") == 921.0
    assert mav.requested == ["SERIAL5_BAUD"]


def test_read_param_returns_none_when_the_fc_does_not_answer():
    mav = FakeMav({})  # nothing echoes
    assert spm.read_param(mav, "SERIAL5_BAUD", timeout=0.05) is None


@pytest.mark.parametrize(
    ("values", "fails"),
    [
        (
            {
                "SERIAL2_PROTOCOL": 2,
                "SERIAL2_BAUD": 57,
                "SERIAL3_PROTOCOL": 5,
                "SERIAL4_PROTOCOL": 2,
                "SERIAL4_BAUD": 115,
                "SERIAL5_PROTOCOL": 2,
                "SERIAL5_BAUD": 921,
            },
            0,
        ),
        # The SiK port still at the Pi's old rate, everything else intended:
        # exactly one parameter differs.
        (
            {
                "SERIAL2_PROTOCOL": 2,
                "SERIAL2_BAUD": 921,
                "SERIAL3_PROTOCOL": 5,
                "SERIAL4_PROTOCOL": 2,
                "SERIAL4_BAUD": 115,
                "SERIAL5_PROTOCOL": 2,
                "SERIAL5_BAUD": 921,
            },
            1,
        ),
        ({}, len(spm.INTENDED)),
    ],
)
def test_verdict_counts(values, fails):
    """The read-back verdict must flag each mismatched or missing parameter."""
    n = 0
    for name, value, _ in spm.INTENDED:
        if not spm.same(values.get(name), value):
            n += 1
    assert n == fails
