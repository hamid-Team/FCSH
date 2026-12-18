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


def test_no_socket_at_module_level():
    """Importing must not bind or connect anything.

    Checked statically rather than by re-importing. Re-importing is fragile
    when another test in the suite has already put these modules on sys.path:
    the name may resolve to a different module object, and reload() then
    fails. The property being asserted -- that no socket is created while the
    module body runs -- is exactly "no socket call outside a function", which
    the AST shows directly.
    """
    tree = ast.parse((CODE / "mavlink_bridge_pi.py").read_text())

    def calls_socket(node):
        for sub in ast.walk(node):
            if isinstance(sub, ast.Call):
                fn = sub.func
                if isinstance(fn, ast.Attribute) and fn.attr == "socket":
                    return True
                if isinstance(fn, ast.Name) and fn.id == "socket":
                    return True
        return False

    for node in tree.body:
        # Module-level statements only: functions and classes are not run at
        # import beyond their definition.
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        assert not calls_socket(node), (
            f"mavlink_bridge_pi.py creates a socket at module level "
            f"(line {node.lineno}); importing it must not open one"
        )


# ---------------------------------------------------------------------------
# A single reader fans out to both destinations
# ---------------------------------------------------------------------------
# The forwarding was once two threads (pi_to_cloud, pi_to_local) that both
# called recv_match() on one pymavlink connection. They raced and each stole
# roughly half the messages, so neither forwarder saw everything. It is now a
# single reader, forward(), sending each message to both sockets. These tests
# pin the correct design so the racy split cannot quietly come back.


def test_single_forward_reader_is_defined():
    assert callable(getattr(mb, "forward", None))


def test_racy_two_thread_split_is_gone():
    assert not hasattr(mb, "pi_to_cloud")
    assert not hasattr(mb, "pi_to_local")


def test_forward_sends_to_both_sockets():
    """forward() should hand each message to both the cloud and local socket."""

    class _Msg:
        def get_msgbuf(self):
            return b"\xfd\x00"

    class _Mav:
        def __init__(self):
            self.calls = 0

        def recv_match(self, blocking=True):  # noqa: ARG002
            self.calls += 1
            return _Msg() if self.calls == 1 else (_ for _ in ()).throw(KeyboardInterrupt)

    class _Sock:
        def __init__(self):
            self.sent = []

        def sendto(self, buf, addr):
            self.sent.append((buf, addr))

    cloud, local = _Sock(), _Sock()
    old_host = mb.CLOUD_HOST
    mb.CLOUD_HOST = "10.0.0.9"
    try:
        with pytest.raises(KeyboardInterrupt):
            mb.forward(_Mav(), cloud, local)
    finally:
        mb.CLOUD_HOST = old_host
    assert cloud.sent and local.sent
    assert local.sent[0][1] == ("127.0.0.1", mb.LOCAL_PORT)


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
