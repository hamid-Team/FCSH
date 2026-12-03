"""Tests for code/mavlink_bridge_pi.py -- the Pi Zero MAVLink bridge.

Most of this module is two infinite forwarding loops that need a radio and a
network, so they are not tested here. What *is* testable is the configuration
those loops depend on: the sysids must not collide, the ports must be the
documented ones, and the module must import without opening a socket.

Run:  pytest tests/test_mavlink_bridge.py -v
"""

import ast
import os
import sys
from pathlib import Path

import pytest

CODE = Path(__file__).resolve().parent.parent / "code"
sys.path.insert(0, str(CODE))

import mavlink_bridge_pi as mb  # noqa: E402


# ---------------------------------------------------------------------------
# Configuration the thesis quotes
# ---------------------------------------------------------------------------


def test_pico_and_pi_sysids_are_distinct():
    assert mb.PICO_SYSID == 250
    assert mb.PI_SYSID == 251
    assert mb.PICO_SYSID != mb.PI_SYSID


def test_neither_sysid_collides_with_the_autopilot():
    # ArduPilot defaults to sysid 1.
    assert 1 not in (mb.PICO_SYSID, mb.PI_SYSID)


def test_default_baud_matches_serial2_baud():
    # SERIAL2_BAUD=921 in ArduPilot means 921600.
    assert mb.MAVLINK_BAUD == 921600


def test_gcs_ports_are_the_mavlink_defaults():
    assert mb.CLOUD_PORT == 14550
    assert mb.LOCAL_PORT == 14551


def test_heartbeat_timeout_is_positive():
    assert mb.HEARTBEAT_TIMEOUT_S > 0


# ---------------------------------------------------------------------------
# Import safety
# ---------------------------------------------------------------------------


def test_import_does_not_open_a_socket(monkeypatch):
    """Importing the module must not bind or connect anything."""
    import importlib

    calls = []
    real_socket = __import__("socket").socket

    def spy(*args, **kwargs):
        calls.append(args)
        return real_socket(*args, **kwargs)

    monkeypatch.setattr("socket.socket", spy)
    importlib.reload(mb)
    assert calls == [], "importing the bridge must not create sockets"
    monkeypatch.undo()
    importlib.reload(mb)


# ---------------------------------------------------------------------------
# The forwarding functions exist and take a mav object
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["pi_to_cloud", "pi_to_local"])
def test_forwarding_functions_are_defined(name):
    fn = getattr(mb, name)
    assert callable(fn)


def test_wait_for_autopilot_takes_a_timeout():
    import inspect

    sig = inspect.signature(mb.wait_for_autopilot)
    assert "timeout_s" in sig.parameters


# ---------------------------------------------------------------------------
# Source hygiene: the loop bodies must not be reached at import
# ---------------------------------------------------------------------------


def test_infinite_loops_live_inside_functions_not_at_module_level():
    """A bare `while True:` at module level would hang the importer."""
    tree = ast.parse((CODE / "mavlink_bridge_pi.py").read_text())
    bool_terms = {k: v for k, v in vars(ast).items() if isinstance(v, type)}

    def is_true_constant(node):
        return (
            isinstance(node, bool_terms.get("Constant", ()))
            and getattr(node, "value", None) is True
        )

    for stmt in tree.body:
        if isinstance(stmt, ast.While):
            assert not is_true_constant(stmt.test), (
                "module-level `while True:` would hang on import"
            )
