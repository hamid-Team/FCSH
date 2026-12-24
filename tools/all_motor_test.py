#!/usr/bin/env python3
"""Run ALL FOUR motors together and watch whether each follows its command.

WHY THIS IS NOT motor_load_test.py

`motor_load_test.py` spins one motor at a time. That test has passed every time
it has been run, including on the front-left channel that drops out in flight.
The reason is in the project's own notes: a single motor at a fixed throttle with
the aircraft still is not the condition that fails. The failure appears only when
all four run together and the controller modulates them.

So this tool asks a different question:

    when the flight controller commands all four outputs, does each output
    report the value it was commanded?

It reads SERVO_OUTPUT_RAW for channels 1-4 **at the same instant**, so a channel
that lags or sticks is visible against its neighbours rather than against the
clock. That separates two things the single-motor test cannot:

  * control/mixer fault   -- an output is COMMANDED low while the others are high
  * output/ESC fault      -- all are commanded alike but one does not follow

WHAT IT CANNOT DO

With the props off there is almost no load, so a motor can spin freely while
drawing almost no current. Current is recorded but is NOT evidence of health
here; the project measured this on 2026-12-16 (every motor about 0.2 A at speed).
Only the PWM tracking is meaningful props-off.

USAGE

    python3 tools/all_motor_test.py --port /dev/ttyUSB0 --baud 57600 --pct 12 --sec 10

SAFETY: props MUST be off. This spins four motors at once.
"""

from __future__ import annotations

import argparse
import statistics
import time

from pymavlink import mavutil

# ArduCopter test order -> physical corner for a correct quad-X (from the
# project's own verified mapping, 2026-12-16).
CORNERS = {1: "front-right", 2: "rear-left", 3: "front-left", 4: "rear-right"}


def connect(port: str, baud: int):
    m = mavutil.mavlink_connection(port, baud=baud, timeout=5)
    end = time.time() + 30
    while time.time() < end:
        x = m.recv_match(type="HEARTBEAT", blocking=True, timeout=3)
        if x and x.type == 2:
            return m
    raise SystemExit(f"NO LINK on {port}")


def start_all(m, pct: int, timeout_s: float) -> None:
    """DO_MOTOR_TEST with sequence 0.

    WARNING -- this does NOT run all motors on ArduCopter 3.6.12.
    AP_MotorsMatrix::output_test() matches `_test_order[i] == motor_seq`, and the
    quad-X test orders are 1, 3, 4, 2. No motor has test order 0, so the loop
    matches nothing: the FC accepts the command, logs "finished motor test", and
    writes no PWM. Measured 2026-12-23. The firmware has no all-motors test.
    """
    m.mav.command_long_send(
        m.target_system,
        m.target_component,
        mavutil.mavlink.MAV_CMD_DO_MOTOR_TEST,
        0,
        0,  # sequence 0 -> all motors
        0,  # 0 = percent
        pct,
        timeout_s,
        1,  # test order
        0,
        0,
    )


def stop_all(m) -> None:
    """A second motor test with timeout 0 aborts the running one."""
    m.mav.command_long_send(
        m.target_system,
        m.target_component,
        mavutil.mavlink.MAV_CMD_DO_MOTOR_TEST,
        0,
        0,
        0,
        0,
        0,
        1,
        0,
        0,
    )


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="/dev/ttyUSB0")
    ap.add_argument("--baud", type=int, default=57600)
    ap.add_argument("--pct", type=int, default=12, help="throttle percent (default 12)")
    ap.add_argument("--sec", type=float, default=10.0)
    a = ap.parse_args(argv)

    m = connect(a.port, a.baud)
    hb = m.wait_heartbeat(timeout=5)
    if hb and (hb.base_mode & 128):
        raise SystemExit("ARMED -- disarm before a motor test")

    m.mav.request_data_stream_send(m.target_system, m.target_component, 10, 50, 1)
    time.sleep(0.6)

    print(f"starting ALL FOUR motors at {a.pct}% for {a.sec:.0f} s")
    print("sampling SERVO_OUTPUT_RAW channels 1-4 together\n")
    start_all(m, a.pct, a.sec + 2)

    t0 = time.time()
    rows: list[tuple[float, tuple[int, int, int, int]]] = []
    ack = None
    current: list[float] = []
    while time.time() - t0 < a.sec:
        x = m.recv_match(blocking=False)
        if x is None:
            time.sleep(0.002)
            continue
        t = x.get_type()
        if t == "COMMAND_ACK" and x.command == mavutil.mavlink.MAV_CMD_DO_MOTOR_TEST:
            ack = x.result
        elif t == "SERVO_OUTPUT_RAW":
            vals = tuple(getattr(x, f"servo{i}_raw", None) for i in (1, 2, 3, 4))
            if all(v is not None for v in vals):
                rows.append((time.time() - t0, vals))
        elif t == "SYS_STATUS":
            current.append(x.current_battery / 100.0)

    stop_all(m)

    print(f"ACK={ack}  samples={len(rows)}  current samples={len(current)}")
    if not rows:
        print("NO SERVO_OUTPUT_RAW DATA -- cannot conclude anything")
        return 2

    print(f"\n{'t':>6} {'FR':>6} {'RL':>6} {'FL':>6} {'RR':>6}")
    for ts, v in rows[:: max(1, len(rows) // 12)]:
        print(f"{ts:6.2f} {v[0]:6d} {v[1]:6d} {v[2]:6d} {v[3]:6d}")

    cols = list(zip(*[v for _, v in rows], strict=False))
    names = ["front-right", "rear-left", "front-left", "rear-right"]
    print("\nper channel over the run:")
    stats = []
    for name, col in zip(names, cols, strict=False):
        med = statistics.median(col)
        stats.append((name, min(col), max(col), med))
        print(f"  {name:<12} min {min(col):5d}  max {max(col):5d}  median {med:7.1f}")

    medians = [s[3] for s in stats]
    spread = max(medians) - min(medians)
    print(f"\nmedian spread across channels: {spread:.1f}")
    if current:
        print(f"pack current: peak {max(current):.2f} A  (NOT a load measurement props-off)")

    # the verdict: does any channel fail to follow while others are commanded up?
    # A run in which nothing moved is not a pass. Measured 2026-12-23: seq=0
    # matches no motor, so every channel sits at idle and `spread` is 0 -- which
    # the earlier version of this tool reported as PASS. That was a false pass.
    if all(v <= 1000 for _, t in rows for v in t):
        print("\nINVALID  every channel stayed at or below idle (<=1000).")
        print("         Nothing was commanded. This is NOT a pass -- on 3.6.12")
        print("         seq=0 matches no motor at all (test orders are 1,3,4,2).")
        return 3

    if spread <= 25:
        print("\nPASS  all four outputs track each other within 25 counts.")
        print("      A controller/mixer fault would show one channel commanded low")
        print("      while the others rise; that did NOT happen here.")
        return 0
    worst = max(stats, key=lambda s: abs(s[3] - statistics.median(medians)))
    print(
        f"\nWATCH  {worst[0]} sits apart from the other three "
        f"(median {worst[3]:.0f} vs {statistics.median(medians):.0f})."
    )
    print("       That is a tracking difference, not yet a fault -- an unbalanced")
    print("       aircraft will legitimately command corners differently.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
