#!/usr/bin/env python3
"""Dump every parameter from the aircraft over the SiK link and flag any that
differ from the expected-value table below.

Run:  python3 tools/report_params.py                     # through the router
      python3 tools/report_params.py --port /dev/ttyUSB0  # direct, router stopped

A serial port has exactly one reader. mavlink-routerd already holds
/dev/ttyUSB0, so opening it here raised "device reports readiness but returned
no data" -- an exception that reads like a hardware fault. The default is now
the router's TCP endpoint, which is the same stream and needs no privileges on
the port. The direct option remains for when the router is stopped.
Prints one line per checked parameter, then the live health panel.
"""

import argparse
import sys
import time

from pymavlink import mavutil

# name -> (expected value or None, note)
EXPECTED = {
    "FRAME_CLASS": (1, "Quad"),
    "FRAME_TYPE": (1, "X"),
    # Quad-X output map as MEASURED on this aircraft (physical motor tests,
    # NOTES/OPEN_WORK.md 2026-12-16): 1->FR, 2->RL, 3->FL, 4->RR, which is
    # SERVO1..4 = 33/36/34/35. This table previously listed 33/34/35/36, the
    # ordering that had been wrongly assumed (1 FR, 2 RR, 3 RL, 4 FL) and that
    # produced a false alarm during the flip investigation. The aircraft was
    # right and this table was wrong; it now matches the measurement.
    "SERVO1_FUNCTION": (33, "Motor1 FR"),
    "SERVO2_FUNCTION": (36, "Motor2 RL"),
    "SERVO3_FUNCTION": (34, "Motor3 FL"),
    "SERVO4_FUNCTION": (35, "Motor4 RR"),
    "MOT_SPIN_ARM": (0.10, "idle"),
    "MOT_SPIN_MIN": (0.12, "min"),
    "MOT_THST_EXPO": (0.65, "default"),
    "MOT_PWM_MIN": (1000, "ESC min"),
    "MOT_PWM_MAX": (2000, "ESC max"),
    # radio endpoints are never exactly 1000/2000; checked as ranges below
    "RC3_MIN": (None, "~1000"),
    "RC3_MAX": (None, "~2000"),
    "RC3_TRIM": (None, "stick down ~1000"),
    "BATT_MONITOR": (4, "V+I"),
    "BATT_CAPACITY": (5200, "mAh"),
    "BATT_VOLT_MULT": (10.74, "calibrated"),
    "BATT_LOW_VOLT": (10.8, "3.6V/cell"),
    "BATT_FS_LOW_ACT": (2, "RTL"),
    "BATT_FS_CRT_ACT": (1, "Land"),
    "ARMING_CHECK": (1, "all on"),
    "COMPASS_USE2": (0, "2nd compass off"),
    "RNGFND_TYPE": (19, "TF-Luna"),
    "SERIAL1_PROTOCOL": (9, "rangefinder"),
}

# watch-only (no "right" value, print current)
WATCH = ["MOT_THST_HOVER", "FS_THR_ENABLE", "FS_THR_VALUE", "SERIAL2_PROTOCOL"]


def connect(port, baud):
    # baud is meaningless over TCP; passing it is harmless but confusing, so it
    # is only used for a serial port.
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


def dump_params(m, wanted):
    """Full list dump, then re-request individually any *wanted* names still
    missing (the SiK link drops parameters now and then)."""
    params = {}
    m.mav.param_request_list_send(m.target_system, m.target_component)
    end = time.time() + 60
    while time.time() < end:
        x = m.recv_match(type="PARAM_VALUE", blocking=False)
        if x is None:
            time.sleep(0.002)
            continue
        params[x.param_id.strip("\x00")] = x.param_value
    # retry the names we care about that did not arrive
    for name in wanted:
        if name in params:
            continue
        for _ in range(5):
            m.mav.param_request_read_send(m.target_system, m.target_component, name.encode(), -1)
            deadline = time.time() + 2
            while time.time() < deadline:
                x = m.recv_match(type="PARAM_VALUE", blocking=False)
                if x is not None and x.param_id.strip("\x00") == name:
                    params[name] = x.param_value
                    break
                time.sleep(0.002)
            if name in params:
                break
    return params


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--port", default="tcp:127.0.0.1:5760",
        help="tcp:127.0.0.1:5760 through mavlink-routerd (default), or a "
             "serial device when the router is stopped",
    )
    ap.add_argument("--baud", type=int, default=57600)
    args = ap.parse_args()

    m = connect(args.port, args.baud)
    wanted = list(EXPECTED) + WATCH
    p = dump_params(m, wanted)
    print("received %d parameters\n" % len(p))

    bad = 0
    print("%-18s %10s %10s  %s" % ("PARAM", "VALUE", "EXPECTED", "NOTE"))
    print("-" * 60)
    for name, (want, note) in EXPECTED.items():
        cur = p.get(name)
        if want is None:
            # watch-only entry: just print the current value
            print("%-18s %10s %10s  %s" % (name, "%g" % cur if cur is not None else "-", "-", note))
            continue
        if cur is None:
            print("%-18s %10s %10s  %s  MISSING" % (name, "-", want, note))
            bad += 1
            continue
        ok = abs(cur - want) < 1e-3 * max(1.0, abs(want))
        flag = "" if ok else "  <-- DIFFERS"
        if not ok:
            bad += 1
        print("%-18s %10.4g %10.4g  %s%s" % (name, cur, want, note, flag))

    print("\nwatch:")
    for name in WATCH:
        print("  %-18s %s" % (name, p.get(name)))

    # live panel
    print("\nlive health (3 s):")
    m.mav.request_data_stream_send(m.target_system, m.target_component, 2, 5, 1)
    s = m.recv_match(type="SYS_STATUS", blocking=True, timeout=8)
    if s:
        print(
            "  battery %.2f V  %d%%  comm-errors %d"
            % (s.voltage_battery / 1000, s.battery_remaining, s.errors_comm)
        )
    deadline = time.time() + 3
    seen = set()
    while time.time() < deadline:
        x = m.recv_match(type="STATUSTEXT", blocking=False)
        if x and ("EKF" in x.text or "B:" in x.text or "RNG" in x.text):
            t = x.text.strip()
            key = t.split("=")[0]
            if key not in seen:
                seen.add(key)
                print("  " + t)

    print("\n%d parameter(s) differ from the expected table." % bad)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
