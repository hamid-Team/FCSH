"""Tests for the LTE helpers: the serving-cell parser and the link supervisor.

Both were written against real hardware output, and both had a bug only a real
run exposed (the parser read one field too far; the supervisor looked for the
word "inet" in `ip -br` output that never prints it). These tests pin the
correct behaviour so neither regression returns.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "pi"))

import at_query  # noqa: E402
import lte_supervisor as sup  # noqa: E402

# A genuine +QENG="servingcell" reply in the SIMCom LTE layout.
QENG = (
    '+QENG: "servingcell","NOCONN","LTE","FDD",302,720,1A2B3C4D,123,'
    "6300,20,5,5,1234,-92,-11,-70,12,-,-\r\nOK"
)
# Older firmware omits the literal "servingcell" and starts at the state.
QENG_OLD = '+QENG: "SEARCH","LTE","FDD",302,720,1A2B3C4D,123,6300,20,5,5,1234,-92,-11,-70,12\r\nOK'


def test_servingcell_parses_the_lte_layout():
    c = at_query.parse_servingcell(QENG)
    assert c["rat"] == "LTE"
    assert c["state"] == "NOCONN"
    assert c["duplex"] == "FDD"
    assert c["mcc"] == "302"
    assert c["mnc"] == "720"
    assert c["cell_id"] == "1A2B3C4D"
    assert c["band"] == "20"
    assert c["rsrp"] == "-92"
    assert c["rsrq"] == "-11"


def test_servingcell_handles_the_older_layout():
    c = at_query.parse_servingcell(QENG_OLD)
    assert c["state"] == "SEARCH"
    assert c["rat"] == "LTE"
    assert c["mcc"] == "302"
    assert c["band"] == "20"


def test_servingcell_returns_empty_not_a_guess():
    assert at_query.parse_servingcell("ERROR") == {}
    assert at_query.parse_servingcell("") == {}
    assert at_query.parse_servingcell("+QENG: short") == {}


def test_servingcell_drops_dash_fields():
    c = at_query.parse_servingcell(
        '+QENG: "servingcell","NOCONN","LTE","FDD",302,720,1A2B3C4D,123,'
        "6300,20,5,5,1234,-92,-,-,12,-,-"
    )
    # A field reported as "-" is unknown and must be absent, not zero.
    assert "rsrq" not in c
    assert c["rsrp"] == "-92"


# ---- supervisor -------------------------------------------------------------


def test_iface_state_detects_address_without_the_word_inet(monkeypatch):
    """`ip -br` prints the address as a bare token; this was a real bug."""
    out = "ppp0             UNKNOWN        10.153.194.139 peer 10.64.64.64/32"
    monkeypatch.setattr(sup, "run", lambda cmd: sup.subprocess.CompletedProcess(cmd, 0, out, ""))
    st = sup.iface_state("ppp0")
    assert st["present"] is True
    assert st["addressed"] is True
    assert st["ip"] == "10.153.194.139"


def test_iface_state_absent_interface_is_not_addressed(monkeypatch):
    monkeypatch.setattr(sup, "run", lambda cmd: sup.subprocess.CompletedProcess(cmd, 0, "", ""))
    st = sup.iface_state("ppp0")
    assert st["present"] is False
    assert st["addressed"] is False


def _state(present, addressed, ip=""):
    return {
        "name": "ppp0",
        "present": present,
        "addressed": addressed,
        "ip": ip,
        "rx": 0,
        "tx": 0,
        "detail": "",
    }


def test_no_ppp_with_wifi_present_is_lost_not_no_path(monkeypatch):
    s = sup.Supervisor()
    monkeypatch.setattr(
        sup,
        "iface_state",
        lambda n: (
            _state(False, False)
            if n == "ppp0"
            else {
                "name": n,
                "present": True,
                "addressed": True,
                "ip": "10.0.0.161",
                "rx": 0,
                "tx": 0,
                "detail": "",
            }
        ),
    )
    monkeypatch.setattr(sup, "route_to", lambda ip: {"ok": True, "text": ""})
    v = s.assess()
    assert v["state"] == "LOST"


def test_no_path_only_when_nothing_has_an_address(monkeypatch):
    s = sup.Supervisor()
    monkeypatch.setattr(sup, "iface_state", lambda n: _state(False, False))
    monkeypatch.setattr(sup, "route_to", lambda ip: {"ok": True, "text": ""})
    assert s.assess()["state"] == "NO_PATH"


def test_lost_link_does_not_withdraw_before_the_timeout(monkeypatch):
    """Withdrawal must wait LOST_AFTER; a single failed probe is not a verdict."""
    calls = []
    monkeypatch.setattr(
        sup, "run", lambda cmd: calls.append(cmd) or sup.subprocess.CompletedProcess(cmd, 0, "", "")
    )
    s = sup.Supervisor()
    s.silent_since = sup.time.time()  # just went silent
    s.apply({"state": "LOST", "why": "probe unanswered", "ppp": {"ip": "1.2.3.4"}})
    assert not any("route" in c[0] for c in calls if isinstance(c, list))
