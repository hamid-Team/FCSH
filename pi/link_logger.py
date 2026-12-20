#!/usr/bin/env python3
"""Record the LTE link over time, so degradation can be seen before loss.

The guard decides on measurements; this keeps them. One CSV row per sample:

    t,state,ppp_ip,rtt_ms,jitter_ms,rsrp_dbm,rsrq_db,band,cell,rate_kbit

Every field is either measured or empty. An empty field means "not available",
never zero: a zero RSRP would read as a terrible signal when it may only mean
the modem did not answer.

Why a history matters more than a display
-----------------------------------------
A link that fails suddenly and a link that degrades first need different
responses. Only a series can tell them apart. Two faults on this bench had no
series to consult: a 34-minute session that ended in silence, and a dropout
that removed the modem from USB. With this file, the next occurrence shows
whether RTT rose or the modem simply vanished.

Usage on the Pi:
    sudo python3 pi/link_logger.py --once                 one row, print it
    sudo python3 pi/link_logger.py --interval 5           append forever
    python3 pi/link_logger.py --csv /path/link.csv --plot  summarise a file
"""

import argparse
import csv
import math
import os
import statistics
import subprocess
import sys
import time

DEFAULT_CSV = "/var/log/lte_link.csv"
FIELDS = [
    "t",
    "state",
    "ppp_ip",
    "rtt_ms",
    "jitter_ms",
    "rsrp_dbm",
    "rsrq_db",
    "band",
    "cell",
    "rate_kbit",
]


def run(cmd, timeout=10):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as e:
        return subprocess.CompletedProcess(cmd, 1, "", str(e))


def _route_ip(iface):
    out = run(["ip", "-4", "-br", "addr", "show", iface]).stdout
    for tok in out.replace("/", " ").split():
        if tok.count(".") == 3 and all(p.isdigit() for p in tok.split(".")):
            return tok
    return ""


def rtt(iface="ppp0", target="8.8.8.8", count=5):
    """Mean and jitter of a short ping bound to the interface."""
    if not _route_ip(iface):
        return "", ""
    out = run(["ping", "-I", iface, "-c", str(count), "-W", "2", target], timeout=25).stdout
    for line in out.splitlines():
        if "min/avg/max" in line and "=" in line:
            parts = line.split("=")[1].split("/")
            try:
                mean = float(parts[1])
                jit = float(line.split("mdev =")[1].split("/")[0]) if "mdev" in line else ""
                return f"{mean:.2f}", (f"{jit:.2f}" if jit != "" else "")
            except (IndexError, ValueError):
                pass
    return "", ""


def cell_and_band():
    """Serving cell from the modem's AT port, via the project's parser."""
    helper = os.path.join(os.path.dirname(os.path.abspath(__file__)), "at_query.py")
    if not os.path.exists(helper):
        return ""
    res = run(["python3", helper], timeout=40)  # at_query discovers its own port
    import json

    for line in res.stdout.splitlines():
        if "parsed serving cell:" in line:
            try:
                c = json.loads(line.split("parsed serving cell:", 1)[1])
            except ValueError:
                continue
            return c
    # No parsed cell: return an empty dict, not an empty string, so the
    # caller's .get() works. (Returning "" crashed the first real sample.)
    return {}


def throughput(iface="ppp0"):
    """kbit/s on a 2 MB fetch through the interface. Empty when it fails."""
    if not _route_ip(iface):
        return ""
    out = run(
        [
            "curl",
            "-s",
            "-o",
            "/dev/null",
            "-w",
            "%{speed_download}",
            "--interface",
            iface,
            "-m",
            "20",
            "https://speed.cloudflare.com/__down?bytes=2000000",
        ],
        timeout=30,
    ).stdout.strip()
    try:
        return f"{float(out) * 8 / 1000:.0f}"
    except ValueError:
        return ""


def sample(with_rate=False):
    state = "OK" if _route_ip("ppp0") else "NO_PATH"
    mean, jit = rtt() if state == "OK" else ("", "")
    c = cell_and_band() if os.path.exists("/dev/ttyUSB0") else {}
    if not isinstance(c, dict):
        c = {}
    return {
        "t": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "state": state,
        "ppp_ip": _route_ip("ppp0"),
        "rtt_ms": mean,
        "jitter_ms": jit,
        "rsrp_dbm": c.get("rsrp", ""),
        "rsrq_db": c.get("rsrq", ""),
        "band": c.get("band", ""),
        "cell": c.get("cell_id", ""),
        "rate_kbit": throughput() if with_rate else "",
    }


def summarise(path):
    """Read the CSV and describe it. Used by --plot and by the tests."""
    rows = []
    try:
        with open(path) as f:
            for r in csv.DictReader(f):
                rows.append(r)
    except OSError:
        return {"rows": 0, "error": f"cannot read {path}"}
    if not rows:
        return {"rows": 0}
    rtts = [float(r["rtt_ms"]) for r in rows if r.get("rtt_ms")]
    rsrps = [float(r["rsrp_dbm"]) for r in rows if r.get("rsrp_dbm")]
    states = {}
    for r in rows:
        states[r.get("state", "?")] = states.get(r.get("state", "?"), 0) + 1
    out = {"rows": len(rows), "states": states, "first": rows[0]["t"], "last": rows[-1]["t"]}
    if rtts:
        srt = sorted(rtts)
        out["rtt"] = {
            "mean": statistics.mean(rtts),
            "min": min(rtts),
            "p95": srt[int(len(srt) * 0.95)] if len(srt) > 1 else srt[0],
            "max": max(rtts),
        }
    if rsrps:
        out["rsrp"] = {"mean": statistics.mean(rsrps), "min": min(rsrps)}
    if math.isclose(out["rows"], 0.0):  # pragma: no cover - defensive
        out["error"] = "no rows"
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--interval", type=float, default=5.0)
    ap.add_argument("--csv", default=DEFAULT_CSV)
    ap.add_argument("--rate", action="store_true", help="also record throughput")
    ap.add_argument("--plot", action="store_true", help="summarise an existing CSV")
    a = ap.parse_args()

    if a.plot:
        print(summarise(a.csv))
        return 0

    if a.once:
        s = sample(a.rate)
        print(",".join(str(s[f]) for f in FIELDS))
        return 0

    new = not os.path.exists(a.csv)
    # Appended forever, so the file is opened for the life of the process and
    # closed only on exit; `with` is used around the loop body instead.
    with open(a.csv, "a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        if new:
            w.writeheader()
        try:
            while True:
                w.writerow(sample(a.rate))
                f.flush()
                time.sleep(a.interval)
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    sys.exit(main())
