"""The aircraft half of the parameter backup: save, verify, restore-readback.

Kept apart from the file format in `param_backup.py` so the format is testable
in CI without a link, while the expectations about THIS firmware -- INT32 only,
read-back required -- can only be exercised against the aircraft.

WHAT A RESTORE PROMISES

`report_params.py` printed 830 of a recorded 831 parameters. A count is not a
proof. `save` here therefore records the count the aircraft itself announces in
its last PARAM_VALUE (`param_count`), and `verify` compares the backup against
it. If the backup is short, the report says **which** names are missing where it
can, and **that it is short** always. An incomplete backup is not called
complete.
"""

from __future__ import annotations

import time

try:
    from pymavlink import mavutil

    HAVE_MAVLINK = True
except ImportError:  # pragma: no cover - CI has pymavlink
    HAVE_MAVLINK = False

from param_backup import Backup


def _int32_type():
    return mavutil.mavlink.MAV_PARAM_TYPE_INT32


def dump_all(m, timeout_s: float = 120.0) -> tuple[dict[str, float], int]:
    """Request every parameter and return (values, announced_count).

    `announced_count` is the `param_count` in the final PARAM_VALUE frame -- the
    aircraft's own statement of how many it has. The download is complete only
    when len(values) >= announced_count.
    """
    values: dict[str, float] = {}
    announced = 0
    m.mav.param_request_list_send(m.target_system, m.target_component)
    end = time.time() + timeout_s
    idle_deadline = None
    while time.time() < end:
        x = m.recv_match(type="PARAM_VALUE", blocking=False)
        if x is None:
            if announced and len(values) >= announced:
                break
            # stop if nothing has arrived for 8 s: the link has gone quiet
            idle_deadline = idle_deadline or time.time() + 8.0
            if time.time() > idle_deadline:
                break
            time.sleep(0.002)
            continue
        idle_deadline = None
        values[x.param_id.strip("\x00")] = float(x.param_value)
        announced = int(x.param_count)
        if announced and len(values) >= announced:
            break
    return values, announced


def request_one(m, name: str, timeout_s: float = 3.0) -> float | None:
    """Ask for a single parameter by name. None if it did not arrive."""
    m.mav.param_request_read_send(m.target_system, m.target_component, name.encode(), -1)
    end = time.time() + timeout_s
    while time.time() < end:
        x = m.recv_match(type="PARAM_VALUE", blocking=False)
        if x is not None and x.param_id.strip("\x00") == name:
            return float(x.param_value)
        time.sleep(0.002)
    return None


def fill_gaps(m, values: dict[str, float], names: list[str]) -> list[str]:
    """Re-request names that should exist but did not arrive in the list dump.

    Returns the names still missing afterwards. The list dump drops frames on a
    contended link; asking for a name individually is cheap and makes the gap
    a measurement rather than a guess.
    """
    still = []
    for name in names:
        if name in values:
            continue
        v = request_one(m, name)
        if v is None:
            still.append(name)
        else:
            values[name] = v
    return still


def completeness(values: dict[str, float], announced: int) -> tuple[bool, str]:
    """Is the dump the whole aircraft, as far as the aircraft itself says?"""
    got = len(values)
    if not announced:
        return False, f"{got} parameters received, but the aircraft never announced a count"
    if got >= announced:
        return True, f"{got} of {announced} announced -- complete"
    return False, f"{got} of {announced} announced -- {announced - got} SHORT, backup is incomplete"


def write_int32(m, name: str, value: float) -> None:
    """The only write this firmware honours: PARAM_SET typed INT32."""
    m.mav.param_set_send(
        m.target_system,
        m.target_component,
        name.encode(),
        int(round(value)),
        _int32_type(),
    )


def restore_with_readback(m, backup: Backup, *, dry_run: bool = False) -> dict:
    """Write every parameter in `backup`, then read every one back.

    Returns a report; it does NOT raise on a mismatch, because a partial restore
    is a fact to record, not an exception to swallow. The caller decides.
    """
    current, _ = dump_all(m)
    mismatched = []
    written = 0
    for name in sorted(backup.values):
        want = backup.values[name]
        have = current.get(name)
        if have is not None and have == want:
            continue
        if have is None:
            mismatched.append((name, want, None))
            continue
        if dry_run:
            written += 1
            continue
        for _ in range(3):
            write_int32(m, name, want)
            rb = request_one(m, name, timeout_s=1.5)
            if rb is not None and abs(rb - want) <= 0.5:
                written += 1
                break
        else:
            rb = request_one(m, name)
            mismatched.append((name, want, rb))

    # the read-back sweep: every name, whether written now or already equal
    bad = []
    for name in sorted(backup.values):
        cur = request_one(m, name)
        if cur is None or abs(cur - backup.values[name]) > 0.5:
            bad.append((name, backup.values[name], cur))
    return {
        "dry_run": dry_run,
        "total": len(backup.values),
        "written": written,
        "mismatched": mismatched,
        "failed_readback": bad,
        "ok": not bad,
    }


def connect(port: str, baud: int = 115200):
    if not HAVE_MAVLINK:
        raise SystemExit("pymavlink not installed")
    if port.startswith(("tcp:", "udp:", "udpin:", "udpout:")):
        m = mavutil.mavlink_connection(port)
    else:
        m = mavutil.mavlink_connection(port, baud=baud)
    end = time.time() + 30
    while time.time() < end:
        x = m.recv_match(type="HEARTBEAT", blocking=True, timeout=3)
        if x and x.type == 2:
            return m
    where = "the router (is mavlink-routerd running?)" if port.startswith("tcp:") else port
    raise SystemExit(f"NO LINK on {where}: no autopilot heartbeat for 30 s")
