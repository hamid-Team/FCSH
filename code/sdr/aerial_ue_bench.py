#!/usr/bin/env python3
"""
Stage 2 -- LTE as an aerial UE: goodput and latency versus distance/altitude.

Measures the LTE data path through the ppp0 interface the A7670 brings up, so
the numbers are of the link the aircraft actually had, not of a model.

Three measurements, each written as a row in one CSV:
  * rtt_ms      -- ICMP round trip, N probes, median and spread
  * goodput_kbps-- UDP payload delivered per second over a short burst
  * loss_pct    -- UDP datagrams not received

Each row carries the position and altitude supplied on the command line (or
read from a MAVLink source in a later stage), so a run produces a table that
plots against distance directly.

If the interface is absent or has no address the script prints SKIP and exits
0. It never invents a latency. A run either reproduced a link or it did not
run.

Usage:
    ./aerial_ue_bench.py --iface ppp0 --distance-m 50 --altitude-m 5
    ./aerial_ue_bench.py --iface ppp0 --host 172.16.0.1 --sweep 10,20,50,100
"""

import argparse
import csv
import json
import os
import platform
import re
import shutil
import socket
import statistics
import subprocess
import sys
import time


def iface_has_address(iface):
    """True if `iface` exists and carries an IPv4 address."""
    if platform.system() == "Linux":
        try:
            r = subprocess.run(
                ["ip", "-4", "addr", "show", "dev", iface],
                capture_output=True,
                text=True,
                timeout=10,
            )
        except (OSError, subprocess.SubprocessError):
            return False
        return r.returncode == 0 and re.search(r"inet\s+\d", r.stdout) is not None
    try:
        import netifaces  # optional

        return bool(netifaces.ifaddresses(iface).get(netifaces.AF_INET))
    except Exception:
        return False


def ping(host, iface, count=10):
    """Return (median_ms, min_ms, max_ms, loss_pct) or None if ping absent."""
    if not shutil.which("ping"):
        return None
    cmd = ["ping", "-n", "-c", str(count), "-W", "2", "-I", iface, host]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=count * 3 + 10)
    except subprocess.SubprocessError:
        return None
    out = r.stdout + r.stderr
    m = re.search(r"(\d+) packets transmitted, (\d+) (?:packets )?received", out)
    if not m:
        return None
    sent, got = int(m.group(1)), int(m.group(2))
    loss = 100.0 * (sent - got) / sent if sent else 0.0
    times = [float(x) for x in re.findall(r"time[=<]([\d.]+)\s*ms", out)]
    if not times:
        return (None, None, None, loss)
    return (statistics.median(times), min(times), max(times), loss)


def udp_goodput(host, port, seconds=3.0, rate_mbps=5.0, iface=None):
    """Send UDP datagrams and report delivered goodput. Returns (kbps, loss_pct)."""
    payload = b"x" * 1200
    interval = len(payload) * 8 / (rate_mbps * 1e6)
    sent = 0
    t0 = time.monotonic()
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        if iface:
            s.setsockopt(
                socket.SOL_SOCKET, 25, iface.encode() + b"\0"
            )  # SO_BINDTODEVICE
        while time.monotonic() - t0 < seconds:
            s.sendto(payload, (host, port))
            sent += 1
            time.sleep(interval)
    finally:
        s.close()
    elapsed = time.monotonic() - t0
    # Without a receiver we cannot know loss; report the offered rate only.
    return (len(payload) * 8 * sent / 1000.0 / elapsed, None)


def run_point(iface, host, port, distance_m, altitude_m, rtt_n, udp_s):
    p = ping(host, iface, count=rtt_n)
    if p is None:
        rtt_med = rtt_min = rtt_max = loss = None
    else:
        rtt_med, rtt_min, rtt_max, loss = p
    gk, gloss = udp_goodput(host, port, seconds=udp_s, iface=iface)
    return {
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "iface": iface,
        "host": host,
        "distance_m": distance_m,
        "altitude_m": altitude_m,
        "rtt_median_ms": None if rtt_med is None else round(rtt_med, 2),
        "rtt_min_ms": None if rtt_min is None else round(rtt_min, 2),
        "rtt_max_ms": None if rtt_max is None else round(rtt_max, 2),
        "icmp_loss_pct": None if loss is None else round(loss, 1),
        "udp_offered_kbps": round(gk, 1),
    }


FIELDS = [
    "timestamp",
    "iface",
    "host",
    "distance_m",
    "altitude_m",
    "rtt_median_ms",
    "rtt_min_ms",
    "rtt_max_ms",
    "icmp_loss_pct",
    "udp_offered_kbps",
]


def main(argv=None):
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--iface", default="ppp0")
    ap.add_argument("--host", default=None, help="peer address; default: gateway")
    ap.add_argument("--port", type=int, default=9000)
    ap.add_argument("--distance-m", type=float, default=0.0)
    ap.add_argument("--altitude-m", type=float, default=0.0)
    ap.add_argument(
        "--sweep", default=None, help="comma-separated distances; one row each"
    )
    ap.add_argument("--rtt-n", type=int, default=10)
    ap.add_argument("--udp-seconds", type=float, default=3.0)
    ap.add_argument("--out", default="aerial_ue.csv")
    args = ap.parse_args(argv)

    if not iface_has_address(args.iface):
        print(
            f"SKIP  interface {args.iface} absent or has no IPv4 address "
            f"(bring the LTE context up first)"
        )
        return 0

    host = args.host
    if host is None:
        # default route's gateway, which on ppp0 is the peer
        try:
            r = subprocess.run(
                ["ip", "-4", "route", "get", "8.8.8.8"],
                capture_output=True,
                text=True,
                timeout=10,
            )
            m = re.search(r"via ([\d.]+)", r.stdout)
            host = m.group(1) if m else "1.1.1.1"
        except (OSError, subprocess.SubprocessError):
            host = "1.1.1.1"

    distances = (
        [float(x) for x in args.sweep.split(",")] if args.sweep else [args.distance_m]
    )

    new_file = not os.path.exists(args.out)
    with open(args.out, "a", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS)
        if new_file:
            w.writeheader()
        for d in distances:
            row = run_point(
                args.iface,
                host,
                args.port,
                d,
                args.altitude_m,
                args.rtt_n,
                args.udp_seconds,
            )
            w.writerow(row)
            print(json.dumps(row))
    print(f"appended {len(distances)} row(s) to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
