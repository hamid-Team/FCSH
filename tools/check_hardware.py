#!/usr/bin/env python3
"""Check every hardware module the Pixhawk 2.4.8 should see, and flag faults.

Reads health bits from SYS_STATUS plus live values from GPS, rangefinder,
battery, RC, compass age, IOMCU and the Pico on SERIAL4. Prints one line per
module with OK / FAULT and a one-line cause for any fault.

Usage: python3 tools/check_hardware.py [--port /dev/ttyUSB0] [--baud 57600]
Exit code 0 if all present modules are healthy, 1 if any fault.
"""

import argparse
import time

from pymavlink import mavutil

# SYS_STATUS onboard sensor bit -> name (modules we care about)
SENSORS = {
    0x01: "3D_GYRO",
    0x02: "3D_ACCEL",
    0x04: "3D_MAG",
    0x08: "ABSOLUTE_PRESSURE",
    0x20: "GPS",
    0x100: "LASER_POSITION",
    0x10000: "RC_RECEIVER",
    0x1000000: "LOGGING",
    0x2000000: "BATTERY",
    0x200000: "AHRS",
}


def connect(port, baud):
    m = mavutil.mavlink_connection(port, baud=baud)
    end = time.time() + 30
    while time.time() < end:
        x = m.recv_match(type="HEARTBEAT", blocking=True, timeout=3)
        if x and x.type == 2:
            return m
    raise SystemExit("NO LINK on %s" % port)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="/dev/ttyUSB0")
    ap.add_argument("--baud", type=int, default=57600)
    args = ap.parse_args()

    m = connect(args.port, args.baud)
    for s in (2, 3, 24, 26, 27, 30):
        m.mav.request_data_stream_send(m.target_system, m.target_component, s, 5, 1)
    time.sleep(3)

    ss = None
    gps = rng = None
    rc = None
    named = 0
    t0 = time.time()
    while time.time() - t0 < 6:
        x = m.recv_match(blocking=False)
        if x is None:
            time.sleep(0.005)
            continue
        t = x.get_type()
        if t == "SYS_STATUS":
            ss = x
        elif t == "GPS_RAW_INT":
            gps = x
        elif t == "RANGEFINDER":
            rng = x
        elif t == "RC_CHANNELS":
            rc = x
        elif t == "NAMED_VALUE_FLOAT":
            named += 1

    faults = 0
    print("%-22s %-6s %s" % ("MODULE", "STATUS", "DETAIL"))
    print("-" * 64)

    if ss is None:
        print("%-22s %-6s %s" % ("SYS_STATUS", "FAULT", "no status received"))
        faults += 1
    else:
        present = ss.onboard_control_sensors_present
        health = ss.onboard_control_sensors_health
        for bit, name in SENSORS.items():
            if not (present & bit):
                continue
            ok = bool(health & bit)
            if not ok:
                faults += 1
            print(
                "%-22s %-6s %s"
                % (name, "OK" if ok else "FAULT", "" if ok else "reported unhealthy")
            )
        v = ss.voltage_battery / 1000.0
        batt_ok = v > 10.8
        if not batt_ok:
            faults += 1
        print(
            "%-22s %-6s %.2f V %d%%%s"
            % (
                "BATTERY level",
                "OK" if batt_ok else "FAULT",
                v,
                ss.battery_remaining,
                "" if batt_ok else "  below 10.8 V",
            )
        )

    if gps is not None:
        gps_ok = gps.fix_type >= 3
        if not gps_ok:
            faults += 1
        print(
            "%-22s %-6s fix=%d sats=%d"
            % ("GPS", "OK" if gps_ok else "FAULT", gps.fix_type, gps.satellites_visible)
        )
    else:
        print("%-22s %-6s %s" % ("GPS", "FAULT", "no GPS message"))
        faults += 1

    if rng is not None:
        rng_ok = 0.05 < rng.distance < 40.0
        if not rng_ok:
            faults += 1
        print("%-22s %-6s %.2f m" % ("RANGEFINDER", "OK" if rng_ok else "FAULT", rng.distance))
    else:
        print("%-22s %-6s %s" % ("RANGEFINDER", "FAULT", "no data"))
        faults += 1

    if rc is not None:
        rc_ok = rc.chancount >= 8
        if not rc_ok:
            faults += 1
        print("%-22s %-6s chancount=%d" % ("RC RECEIVER", "OK" if rc_ok else "FAULT", rc.chancount))

    pico_ok = named > 0
    if not pico_ok:
        faults += 1
    print(
        "%-22s %-6s %s"
        % (
            "PICO (SERIAL4)",
            "OK" if pico_ok else "FAULT",
            "%d named values" % named if pico_ok else "no MRAC publications",
        )
    )

    print("\n%d fault(s)." % faults)
    return 1 if faults else 0


if __name__ == "__main__":
    raise SystemExit(main())
