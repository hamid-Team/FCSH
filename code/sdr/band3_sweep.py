#!/usr/bin/env python3
"""
Stage 1 -- SDR as a sensing payload.

Sweeps the LTE Band 3 downlink (1805--1880 MHz) and records power spectral
density to CSV, tagged with wall-clock time so a capture can be joined to the
flight log by timestamp.

Two backends, chosen at run time:
  * rtl_power  -- RTL-SDR; receive-only, cheapest, the default
  * hackrf_sweep -- HackRF One; wider range, 8-bit

If neither radio is attached the script prints SKIP and exits 0. It never
fabricates a trace: a run either produced a CSV or it did not run.

Usage:
    ./band3_sweep.py --minutes 5 --out band3.csv
    ./band3_sweep.py --minutes 30 --backend hackrf
    ./band3_sweep.py --selftest          # synthetic, clearly marked
"""

import argparse
import csv
import datetime as dt
import shutil
import subprocess
import sys
import tempfile
import os

BAND3_START_HZ = 1805_000_000
BAND3_STOP_HZ = 1880_000_000

# EARFCN 1200 -> 1805.0 MHz, the cell this project configured (Appendix E).
CELL_ARFCN_HZ = 1805_000_000


def have(cmd):
    return shutil.which(cmd) is not None


def detect_backend(preferred=None):
    """Return 'rtl', 'hackrf', or None. Does not probe hardware, only tools."""
    candidates = [preferred] if preferred else ["rtl", "hackrf"]
    for name in candidates:
        if name == "rtl" and have("rtl_power"):
            return "rtl"
        if name == "hackrf" and have("hackrf_sweep"):
            return "hackrf"
    return None


def radio_is_present(backend):
    """Cheap, non-destructive probe. Returns True/False, never raises."""
    try:
        if backend == "rtl":
            r = subprocess.run(
                ["rtl_test", "-t"], capture_output=True, text=True, timeout=15
            )
            return "No supported devices" not in (r.stdout + r.stderr)
        if backend == "hackrf":
            r = subprocess.run(
                ["hackrf_info"], capture_output=True, text=True, timeout=15
            )
            return r.returncode == 0 and "No HackRF boards found" not in r.stdout
    except (OSError, subprocess.SubprocessError):
        return False
    return False


def run_sweep(backend, minutes, out_path):
    """Run the sweep, writing rtl_power's native CSV. Returns the file path."""
    if backend == "rtl":
        # -f start:stop:step, -i interval seconds, -g gain dB, -1 single pass
        cmd = [
            "rtl_power",
            "-f",
            f"{BAND3_START_HZ}:{BAND3_STOP_HZ}:1M",
            "-i",
            "1",
            "-g",
            "40",
            "-1",
        ]
    else:  # hackrf
        cmd = [
            "hackrf_sweep",
            "-f",
            f"{BAND3_START_HZ // 1_000_000}:{BAND3_STOP_HZ // 1_000_000}",
            "-l",
            "32",
            "-g",
            "32",
            "-w",
            "100000",
        ]

    end = dt.datetime.now() + dt.timedelta(minutes=minutes)
    with open(out_path, "w", newline="") as fh:
        # One invocation per pass; loop until the deadline.
        while dt.datetime.now() < end:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
            if r.returncode != 0:
                print(
                    f"[warn] {cmd[0]} rc={r.returncode}: {r.stderr.strip()[:200]}",
                    file=sys.stderr,
                )
                return None
            fh.write(r.stdout)
            fh.flush()
    return out_path


def summarise(csv_path):
    """Find the strongest bin in an rtl_power CSV and say where it is."""
    peak_hz, peak_db = None, None
    with open(csv_path) as fh:
        for row in csv.reader(fh):
            if len(row) < 7:
                continue
            try:
                start, step = float(row[2]), float(row[4])
                psd = [float(x) for x in row[6:] if x not in ("", "-")]
            except ValueError:
                continue
            for i, v in enumerate(psd):
                if peak_db is None or v > peak_db:
                    peak_db, peak_hz = v, start + i * step
    return peak_hz, peak_db


def selftest(out_path):
    """Write a clearly synthetic trace so the format/pipeline can be tested
    with no radio. Every row carries source=synthetic."""
    import math

    base = dt.datetime.now().replace(microsecond=0)
    with open(out_path, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(
            [
                "source",
                "datetime_iso",
                "start_hz",
                "stop_hz",
                "step_hz",
                "bins",
                "psd_db",
            ]
        )
        for t in range(3):
            ts = base + dt.timedelta(seconds=t)
            bins, step = 64, (BAND3_STOP_HZ - BAND3_START_HZ) / 64
            psd = []
            for i in range(bins):
                f = BAND3_START_HZ + i * step
                # a synthetic peak at the configured cell, -60 dBm, plus floor
                d = -95 + 35 * math.exp(-((f - CELL_ARFCN_HZ) ** 2) / (2 * 5e6**2))
                psd.append(round(d, 1))
            w.writerow(
                [
                    "synthetic",
                    ts.isoformat(sep=" "),
                    int(BAND3_START_HZ),
                    int(BAND3_STOP_HZ),
                    int(step),
                    bins,
                ]
                + psd
            )
    return out_path


def main(argv=None):
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--minutes", type=float, default=1.0)
    ap.add_argument("--backend", choices=["rtl", "hackrf"], default=None)
    ap.add_argument("--out", default=None)
    ap.add_argument(
        "--selftest",
        action="store_true",
        help="synthetic trace for pipeline testing, no radio",
    )
    args = ap.parse_args(argv)

    out = args.out or os.path.join(
        tempfile.gettempdir(), f"band3_{dt.datetime.now():%Y%m%d_%H%M%S}.csv"
    )

    if args.selftest:
        selftest(out)
        hz, db = summarise(out)
        print(f"selftest: wrote {out}")
        print(f"selftest: peak {hz / 1e6:.3f} MHz at {db} dB (synthetic)")
        return 0

    backend = detect_backend(args.backend)
    if backend is None:
        print("SKIP  no SDR tool found (need rtl_power or hackrf_sweep)")
        return 0
    if not radio_is_present(backend):
        print(f"SKIP  {backend} tool present but no {backend} radio attached")
        return 0

    print(
        f"backend={backend} band={BAND3_START_HZ / 1e6:.0f}-"
        f"{BAND3_STOP_HZ / 1e6:.0f} MHz minutes={args.minutes}"
    )
    path = run_sweep(backend, args.minutes, out)
    if path is None:
        print("FAIL  sweep produced no data")
        return 1
    hz, db = summarise(path)
    if hz is None:
        print(f"FAIL  {path} contained no parseable bins")
        return 1
    print(f"wrote {path}")
    print(f"peak {hz / 1e6:.3f} MHz at {db:.1f} dB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
