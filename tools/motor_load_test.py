#!/usr/bin/env python3
"""Sustained motor test: spin each motor for N seconds and watch the current draw.

This catches the fault a short motor test hides: a motor/ESC/connector that
spins for 1-3 s then loses power while its output command stays high.

For each motor we record:
  - the commanded output PWM (SERVO_OUTPUT_RAW) -- should stay high the whole run
  - the pack current (SYS_STATUS)              -- should stay elevated, not collapse

A healthy motor draws current for the whole run. A bad one shows the PWM still
high but the current falling back toward idle (the front-left fault, 2026-12-13:
6.2 A -> 0.1 A after ~2 s while output stayed at 1600).

Usage:
  python3 tools/motor_load_test.py                 # all four, 15 s, 60%
  python3 tools/motor_load_test.py --motor 4 --sec 15 --pct 60
  python3 tools/motor_load_test.py --port /dev/ttyUSB0 --baud 57600

Output order is the ArduCopter motor TEST order, which for a correct quad-X is
  test 1=front-right  2=rear-left  3=front-left  4=rear-right
(this script prints the physical corner so there is no ambiguity).

SAFETY: props must be off or the aircraft held down. The test spins real motors.
"""

import argparse
import statistics
import time

from pymavlink import mavutil

# test-order -> physical corner for a correct quad-X
TEST_CORNER = {1: "front-right", 2: "rear-left", 3: "front-left", 4: "rear-right"}


def connect(port, baud):
    m = mavutil.mavlink_connection(port, baud=baud)
    end = time.time() + 30
    while time.time() < end:
        x = m.recv_match(type="HEARTBEAT", blocking=True, timeout=3)
        if x and x.type == 2:
            return m
    raise SystemExit("NO LINK on %s" % port)


def run_motor(m, seq, pct, sec):
    """Spin one motor and return (max_pwm, current samples)."""
    # request SERVO output and battery at a decent rate
    m.mav.request_data_stream_send(m.target_system, m.target_component, 10, 20, 1)
    m.mav.request_data_stream_send(m.target_system, m.target_component, 2, 5, 1)
    time.sleep(0.5)

    cmd_timeout = max(5, sec)
    m.mav.command_long_send(
        m.target_system,
        m.target_component,
        mavutil.mavlink.MAV_CMD_DO_MOTOR_TEST,
        0,
        seq,  # motor sequence (test order)
        0,  # 0 = percent
        pct,  # throttle percent
        cmd_timeout,
        1,
        0,
        0,
    )

    out_idx = seq - 1  # SERVO_OUTPUT_RAW servoN_raw index (0-based field)
    cur = []
    pwms = []
    t0 = time.time()
    ack = None
    # sample only while the command is still running (the motor test stops
    # itself at `sec`); add a small guard but never sample past the stop.
    end = t0 + sec
    while time.time() - t0 < sec:
        x = m.recv_match(blocking=False)
        if x is None:
            time.sleep(0.004)
            continue
        tt = x.get_type()
        if tt == "COMMAND_ACK":
            ack = x.result
        elif tt == "SERVO_OUTPUT_RAW":
            val = getattr(x, "servo%d_raw" % seq, None)
            if val is not None:
                pwms.append((time.time() - t0, val))
        elif tt == "SYS_STATUS":
            cur.append((time.time() - t0, x.current_battery / 100.0))
    return ack, pwms, cur


def analyse(name, pwms, cur):
    """Return a verdict dict for one motor run."""
    if not cur:
        return {
            "corner": name,
            "verdict": "NO DATA",
            "peak_a": 0,
            "end_a": 0,
            "peak_pwm": 0,
            "end_pwm": 0,
        }
    # ignore the first 0.5 s (spin-up) and last 0.5 s (wind-down)
    body = [(t, a) for t, a in cur if t > 0.5 and t < max(t for t, _ in cur) - 0.5]
    if not body:
        body = cur
    peak_a = max(a for _, a in cur)
    # current at the end of the body
    end_a = statistics.median([a for _, a in body[-5:]]) if body else 0
    peak_pwm = max(p for _, p in pwms) if pwms else 0
    end_pwm = statistics.median([p for _, p in pwms[-5:]]) if pwms else 0

    # Fault signature: PWM stayed high but current collapsed.
    pwm_held = end_pwm > 1200
    current_collapsed = (peak_a > 2.0) and (end_a < max(1.0, peak_a * 0.25))
    if pwm_held and current_collapsed:
        verdict = "FAIL -- current collapsed (motor/ESC/connector cut out)"
    elif peak_a < 0.5:
        verdict = "FAIL -- never drew current (dead output or no motor)"
    elif pwm_held:
        verdict = "PASS -- drew current for the whole run"
    else:
        verdict = "INCONCLUSIVE -- output command did not stay high"
    return {
        "corner": name,
        "verdict": verdict,
        "peak_a": peak_a,
        "end_a": end_a,
        "peak_pwm": peak_pwm,
        "end_pwm": end_pwm,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="/dev/ttyUSB0")
    ap.add_argument("--baud", type=int, default=57600)
    ap.add_argument(
        "--motor",
        type=int,
        choices=[1, 2, 3, 4],
        default=0,
        help="test-order motor to run; 0 = all four",
    )
    ap.add_argument("--sec", type=float, default=15.0)
    ap.add_argument("--pct", type=int, default=60)
    args = ap.parse_args()

    m = connect(args.port, args.baud)
    hb = m.wait_heartbeat(timeout=5)
    if hb and (hb.base_mode & 128):
        raise SystemExit("ARMED -- disarm before a motor load test")

    motors = [args.motor] if args.motor else [1, 2, 3, 4]
    results = []
    for seq in motors:
        corner = TEST_CORNER.get(seq, "?")
        print(
            "\n=== test %d  %s : %d%% for %.0f s ===" % (seq, corner, args.pct, args.sec),
            flush=True,
        )
        ack, pwms, cur = run_motor(m, seq, args.pct, args.sec)
        r = analyse(corner, pwms, cur)
        r["ack"] = ack
        results.append(r)
        print(
            "   ack=%s  peak %.1f A -> end %.1f A   pwm peak %d end %d"
            % (ack, r["peak_a"], r["end_a"], r["peak_pwm"], r["end_pwm"]),
            flush=True,
        )
        print("   VERDICT: %s" % r["verdict"], flush=True)
        time.sleep(1.5)

    print("\n================ SUMMARY ================")
    bad = 0
    for r in results:
        mark = "" if r["verdict"].startswith("PASS") else "  <-- CHECK"
        if not r["verdict"].startswith("PASS"):
            bad += 1
        print("  %-12s %-55s%s" % (r["corner"], r["verdict"], mark))
    print("\n%d motor(s) failed the sustained-load test." % bad)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
