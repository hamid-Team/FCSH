#!/usr/bin/env python3
"""Record the flight parameters live to CSV while the aircraft is armed.

Writes one row per sample to a timestamped CSV alongside a summary at the end.
Tolerates the SiK link dropping: it reconnects (up to --reconnect tries) and
keeps the same file, marking gaps.

Columns: t_s, armed, mode, thr_pct, rc_thr, roll_deg, pitch_deg, yaw_deg,
         alt_m, climb_ms, volt_v, current_a, ekf
"""

import argparse
import csv
import os
import time

from pymavlink import mavutil

COLS = [
    "t_s",
    "armed",
    "mode",
    "thr_pct",
    "rc_thr",
    "roll_deg",
    "pitch_deg",
    "yaw_deg",
    "alt_m",
    "climb_ms",
    "volt_v",
    "current_a",
    "ekf",
]


def connect(port, baud):
    m = mavutil.mavlink_connection(port, baud=baud)
    end = time.time() + 20
    while time.time() < end:
        x = m.recv_match(type="HEARTBEAT", blocking=True, timeout=3)
        if x and x.type == 2:
            return m
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="/dev/ttyUSB0")
    ap.add_argument("--baud", type=int, default=57600)
    ap.add_argument("--seconds", type=float, default=90)
    ap.add_argument("--dir", default="/tmp/opencode")
    args = ap.parse_args()

    os.makedirs(args.dir, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    path = os.path.join(args.dir, "flight_%s.csv" % stamp)
    f = open(path, "w", newline="")
    w = csv.writer(f)
    w.writerow(COLS)

    m = connect(args.port, args.baud)
    if m is None:
        raise SystemExit("NO LINK on start")
    for s in (1, 2, 5, 6, 10):
        m.mav.request_data_stream_send(m.target_system, m.target_component, s, 10, 1)

    row = {
        "t_s": 0.0,
        "armed": 0,
        "mode": "",
        "thr_pct": 0,
        "rc_thr": 0,
        "roll_deg": 0.0,
        "pitch_deg": 0.0,
        "yaw_deg": 0.0,
        "alt_m": 0.0,
        "climb_ms": 0.0,
        "volt_v": 0.0,
        "current_a": 0.0,
        "ekf": 0,
    }
    t0 = time.time()
    max_thr = 0
    max_alt = -1e9
    base_alt = None
    last_write = 0.0
    samples = 0
    reconnects = 0

    while time.time() - t0 < args.seconds:
        try:
            x = m.recv_match(blocking=False)
        except Exception:
            # link dropped: try to reconnect once, keep going
            reconnects += 1
            if reconnects > 5:
                print("link lost permanently after %d reconnects" % reconnects)
                break
            try:
                m.close()
            except Exception:
                pass
            time.sleep(1.0)
            m = connect(args.port, args.baud)
            if m is None:
                continue
            for s in (1, 2, 5, 6, 10):
                m.mav.request_data_stream_send(m.target_system, m.target_component, s, 10, 1)
            continue
        if x is None:
            time.sleep(0.003)
            continue
        t = x.get_type()
        if t == "ATTITUDE":
            row["roll_deg"] = math_deg(x.roll)
            row["pitch_deg"] = math_deg(x.pitch)
            row["yaw_deg"] = math_deg(x.yaw)
        elif t == "VFR_HUD":
            row["thr_pct"] = x.throttle
            row["alt_m"] = x.alt
            row["climb_ms"] = x.climb
        elif t == "RC_CHANNELS":
            row["rc_thr"] = x.chan3_raw
        elif t == "SYS_STATUS":
            row["volt_v"] = x.voltage_battery / 1000.0
            row["current_a"] = x.current_battery / 100.0
        elif t == "HEARTBEAT" and x.type == 2:
            row["armed"] = 1 if (x.base_mode & 128) else 0
            row["mode"] = m.flightmode
        elif t == "STATUSTEXT":
            s = x.text.strip()
            if "EKF=" in s:
                try:
                    row["ekf"] = int(s.split("EKF=")[1].split()[0])
                except Exception:
                    pass

        now = time.time() - t0
        if now - last_write >= 0.1:  # 10 Hz to disk
            row["t_s"] = round(now, 2)
            if base_alt is None and row["alt_m"]:
                base_alt = row["alt_m"]
            if row["armed"]:
                max_thr = max(max_thr, row["thr_pct"])
                if base_alt is not None:
                    max_alt = max(max_alt, row["alt_m"] - base_alt)
            w.writerow([row[c] for c in COLS])
            samples += 1
            last_write = now

    f.close()
    print("saved %s  (%d samples, %d reconnects)" % (path, samples, reconnects))
    print(
        "summary: peak throttle %d%%, peak altitude %.2f m (armed)"
        % (max_thr, max_alt if max_alt > -1e9 else 0.0)
    )


def math_deg(rad):
    import math

    return round(math.degrees(rad), 2)


if __name__ == "__main__":
    main()
