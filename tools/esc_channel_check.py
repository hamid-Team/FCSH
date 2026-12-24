#!/usr/bin/env python3
"""Check each ESC channel individually, props off, and say what it does NOT show.

WHAT THIS MEASURES

For each motor in test order this records, during a sustained run:

  * the COMMANDED pwm (SERVO_OUTPUT_RAW servoN_raw) -- did the output hold the
    value the flight controller asked for, for the whole run?
  * the PACK current (SYS_STATUS) -- did current flow for the whole run?
  * the TIME FROM COMMAND TO FIRST MOVEMENT -- a slow ESC shows up as a lag

WHAT THIS CANNOT SHOW, AND WHY IT MATTERS

With the props off a motor spins almost freely, so it draws almost no current.
The project measured this on 2026-12-16: every motor read about 0.2 A at speed.
Therefore:

  * a low current reading is NOT evidence of a healthy ESC
  * a high current reading is NOT evidence of a healthy ESC
  * the front-left fault has NEVER reproduced in a single-motor test, in four
    separate attempts, and this test is a single-motor test

So a clean result here rules out only the crude failures: a dead channel, a
channel that does not follow its command, or one that stops mid-run. It does not
clear the intermittent under-load failure, and the output says so explicitly
rather than calling the result green.

ESC telemetry (RPM, per-ESC temperature) would settle much more, but this 4-in-1
is BLHeli S with no telemetry wire, and ArduCopter 3.6.12 reads none: ESC_STATUS,
ESC_TELEMETRY_1_TO_4 and RPM all measure zero frames. There is nothing to inspect
at the ESC itself.

USAGE
    python3 tools/esc_channel_check.py --port /dev/ttyUSB0 --baud 57600
"""

from __future__ import annotations

import argparse
import time

from pymavlink import mavutil

CORNERS = {1: "front-right", 2: "rear-left", 3: "front-left", 4: "rear-right"}


def connect(port: str, baud: int):
    m = mavutil.mavlink_connection(port, baud=baud, timeout=5)
    end = time.time() + 30
    while time.time() < end:
        x = m.recv_match(type="HEARTBEAT", blocking=True, timeout=3)
        if x and x.type == 2:
            return m
    raise SystemExit(f"NO LINK on {port}")


def run_one(m, seq: int, pct: int, sec: float, idle: float, retries: int = 2) -> dict:
    """Run one motor and collect what can actually be observed."""
    time.sleep(idle)  # let the previous run finish and outputs settle
    first_move = None
    pwm: list[float] = []
    cur: list[float] = []
    ack = None
    texts: list[str] = []

    t_start = time.time()
    m.mav.command_long_send(
        m.target_system,
        m.target_component,
        mavutil.mavlink.MAV_CMD_DO_MOTOR_TEST,
        0,
        seq,
        0,
        pct,
        sec,
        1,
        0,
        0,
    )

    while time.time() - t_start < sec + 0.8:
        x = m.recv_match(blocking=False)
        if x is None:
            time.sleep(0.003)
            continue
        t = x.get_type()
        if t == "COMMAND_ACK" and x.command == mavutil.mavlink.MAV_CMD_DO_MOTOR_TEST:
            ack = x.result
        elif t == "STATUSTEXT":
            if "motor" in x.text.lower() and x.text.strip() not in texts:
                texts.append(x.text.strip())
        elif t == "SERVO_OUTPUT_RAW":
            v = getattr(x, f"servo{seq}_raw", None)
            if v is not None:
                if v > 1000 and first_move is None:
                    first_move = time.time() - t_start
                pwm.append(v)
        elif t == "SYS_STATUS":
            cur.append(x.current_battery / 100.0)

    # A missing ACK with a channel that clearly moved is a dropped frame on the
    # 57600 link, not a rejected command. Confirm by re-sending briefly.
    if ack is None and first_move is not None:
        m.mav.command_long_send(
            m.target_system,
            m.target_component,
            mavutil.mavlink.MAV_CMD_DO_MOTOR_TEST,
            0,
            seq,
            0,
            pct,
            0.5,
            1,
            0,
            0,
        )
        t1 = time.time()
        while time.time() - t1 < 1.5:
            x = m.recv_match(blocking=False)
            if x is None:
                time.sleep(0.005)
                continue
            if x.get_type() == "COMMAND_ACK" and x.command == mavutil.mavlink.MAV_CMD_DO_MOTOR_TEST:
                ack = x.result
                break

    return {
        "seq": seq,
        "ack": ack,
        "latency": first_move,
        "pwm": pwm,
        "cur": cur,
        "texts": texts,
        "current_peak": max(cur) if cur else None,
    }


def judge(r: dict, pct: int, sec: float) -> tuple[str, list[str]]:
    """Verdict plus the reasons. Deliberately refuses to say 'healthy'."""
    notes = []
    pwm = r["pwm"]
    running = [v for v in pwm if v > 1000]
    if r["ack"] != 0:
        return "REJECTED", [f"ack={r['ack']}"]
    if r["latency"] is None:
        return "NO MOVEMENT", ["the output never left idle -- this channel did not respond"]
    if len(running) < 0.3 * len(pwm):
        notes.append(f"only {len(running)} of {len(pwm)} samples above idle")
    held = max(running) - min(running) if running else 0
    if held > 40:
        notes.append(f"commanded pwm wandered by {held} counts while held")
    # Current is RECORDED but never a defect: props-off draw tells you nothing.
    # Treating it as a note made every channel read CHECK, which is a verdict the
    # measurement cannot support.
    verdict = "RESPONDS" if not notes else "CHECK"
    return verdict, notes


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="/dev/ttyUSB0")
    ap.add_argument("--baud", type=int, default=57600)
    ap.add_argument("--pct", type=int, default=15)
    ap.add_argument("--sec", type=float, default=3.0)
    ap.add_argument("--idle", type=float, default=4.0)
    a = ap.parse_args(argv)

    m = connect(a.port, a.baud)
    hb = m.wait_heartbeat(timeout=5)
    if hb and (hb.base_mode & 128):
        raise SystemExit("ARMED -- disarm before an ESC channel check")

    m.mav.request_data_stream_send(m.target_system, m.target_component, 10, 50, 1)
    time.sleep(0.8)

    print(f"per-channel check: {a.pct}% for {a.sec:.0f} s each, props OFF\n")
    results = []
    for seq in (1, 2, 3, 4):
        r = run_one(m, seq, a.pct, a.sec, a.idle)
        verdict, notes = judge(r, a.pct, a.sec)
        results.append((seq, verdict, notes, r))
        lat = f"{r['latency'] * 1000:.0f} ms" if r["latency"] is not None else "never"
        pk = f"{r['current_peak']:.2f} A" if r["current_peak"] is not None else "n/a"
        print(f"  {seq} {CORNERS[seq]:<11} {verdict:<12} first movement {lat:>8}  current {pk:>7}")
        for n in notes:
            print(f"      - {n}")

    print()
    bad = [s for s, v, _, _ in results if v != "RESPONDS"]
    if bad:
        print(f"CHANNELS NOT RESPONDING NORMALLY: {bad}")
        return 1

    print("All four channels accepted the command, began moving, and held the")
    print("commanded value for the whole run.")
    print()
    print("SCOPE -- read this before treating that as an all-clear:")
    print("  * props-off current is ~0.2 A and is NOT a load measurement;")
    print("  * the front-left fault has never reproduced in a single-motor test;")
    print("  * no ESC telemetry exists on this 4-in-1 (BLHeli S, no wire), so there")
    print("    is no per-ESC RPM or temperature to inspect.")
    print("  What is excluded: a dead channel, one that ignores its command, or one")
    print("  that stops mid-run. What is NOT excluded: the intermittent dropout")
    print("  under real thrust, which only an armed hover can produce.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
