#!/usr/bin/env python3
"""
Stage 3 -- the autonomic manager over the three links (MAPE-K, not a RIC).

This is the cheap, honest version of the OpenRAN idea. It is an autonomic
manager in the sense of Kephart & Chess (Appendix C, sec:app:mapek): a
monitor that observes the managed elements, an analysis that scores them, a
plan that picks a policy, and an execute that switches the active link --
sharing one knowledge base (the policy file).

It is NOT a 3GPP near-real-time RIC:
  * there is no E2 interface, because srsRAN 4G has none;
  * there is no xApp container or E2 service model;
  * the "policy" is a YAML file the operator edits, not an O-RAN artifact.

The scripts record that distinction in every output so no result can be
mistaken for RAN-side control.

Links modelled (matching the thesis):
  sik    433 MHz MAVLink telemetry -- the only proven MAVLink transport
  lte    4G/LTE through ppp0        -- transport, not control
  openhd 5.8 GHz video              -- one direction, one frame recorded

Usage:
    ./link_manager.py --config links.yaml --once
    ./link_manager.py --config links.yaml --interval 2 --log mapek.csv
"""

import argparse
import csv
import json
import os
import re
import subprocess
import sys
import time

try:
    import yaml
except ImportError:  # keep the script runnable without pyyaml
    yaml = None

MANAGER_KIND = "autonomic-manager (MAPE-K). NOT a 3GPP near-RT RIC; no E2."

DEFAULT_POLICY = {
    "links": {
        "sik": {"role": "control", "weight": 3},
        "lte": {"role": "transport", "weight": 2},
        "openhd": {"role": "video", "weight": 1},
    },
    # a link is usable if its health >= this
    "thresholds": {"usable": 0.5, "preferred": 0.8},
    # never put a >100 ms link in a control role
    "max_control_rtt_ms": 100.0,
}


def load_policy(path):
    if path and os.path.exists(path):
        if yaml is None:
            print("SKIP  pyyaml not installed; cannot read policy", file=sys.stderr)
            return None
        with open(path) as fh:
            pol = yaml.safe_load(fh) or {}
        base = json.loads(json.dumps(DEFAULT_POLICY))
        base.update(pol)
        return base
    return DEFAULT_POLICY


# ---- MONITOR -------------------------------------------------------------
def monitor_link(name, cfg):
    """Observe one link. Returns a dict of raw readings; never raises."""
    m = {
        "link": name,
        "role": cfg.get("role"),
        "up": False,
        "rtt_ms": None,
        "err": None,
    }
    if name == "lte":
        try:
            r = subprocess.run(
                ["ip", "-4", "addr", "show", "dev", "ppp0"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            if r.returncode != 0 or not re.search(r"inet\s+\d", r.stdout):
                m["err"] = "ppp0 has no address"
                return m
            m["up"] = True
            p = subprocess.run(
                ["ping", "-n", "-c", "3", "-W", "2", "-I", "ppp0", "1.1.1.1"],
                capture_output=True,
                text=True,
                timeout=15,
            )
            t = re.findall(r"time=([\d.]+)", p.stdout)
            if t:
                m["rtt_ms"] = round(sorted(float(x) for x in t)[len(t) // 2], 2)
        except (OSError, subprocess.SubprocessError) as e:
            m["err"] = str(e)[:80]
    elif name == "sik":
        # SiK is a serial MAVLink link; presence is a device node, health is
        # whether a heartbeat arrives. Heartbeat check is left to pymavlink in
        # a live run; here we report device presence only.
        for dev in ("/dev/ttyUSB0", "/dev/ttyAMA0", "/dev/serial0"):
            if os.path.exists(dev):
                m["up"] = True
                m["err"] = None
                m["device"] = dev
                break
        else:
            m["err"] = "no SiK serial device"
    elif name == "openhd":
        # OpenHD ground receiver exposes a UDP video stream; presence is the
        # interface, health is whether frames arrive (checked live elsewhere).
        for dev in ("wlan0", "eth0"):
            # A minimal container has no `ip` command at all: treat that as
            # "the interface is not up", never as a crash.
            try:
                r = subprocess.run(
                    ["ip", "-4", "addr", "show", "dev", dev],
                    capture_output=True, text=True, timeout=10,
                )
            except (OSError, subprocess.SubprocessError):
                m["err"] = "ip command unavailable"
                return m
            if r.returncode == 0 and "state UP" in r.stdout:
                m["up"] = True
                m["device"] = dev
                break
        if not m["up"]:
            m["err"] = "no OpenHD receiver interface"
    return m


# ---- ANALYSE -------------------------------------------------------------
def analyse(m, policy):
    """Score a link 0..1 against the policy."""
    score = 0.0
    if m["up"]:
        score = 0.6
        if m["rtt_ms"] is not None:
            cap = policy["max_control_rtt_ms"]
            # RTT 0 -> +0.4 ; RTT >= cap -> +0
            score += 0.4 * max(0.0, 1.0 - m["rtt_ms"] / cap)
    return round(score, 3)


# ---- PLAN ---------------------------------------------------------------
def plan(scored, policy):
    """Choose the active link and whether its role permits control."""
    usable = policy["thresholds"]["usable"]
    candidates = [s for s in scored if s["score"] >= usable]
    candidates.sort(
        key=lambda s: (
            -s["score"],
            -policy["links"].get(s["link"], {}).get("weight", 0),
        )
    )
    if not candidates:
        return {
            "active": None,
            "reason": "no link above usable threshold",
            "control_allowed": False,
        }
    best = candidates[0]
    ctrl_ok = best["role"] == "control" or (
        best["rtt_ms"] is not None and best["rtt_ms"] <= policy["max_control_rtt_ms"]
    )
    return {
        "active": best["link"],
        "score": best["score"],
        "reason": f"highest scoring usable link ({best['role']})",
        "control_allowed": bool(ctrl_ok and best["role"] == "control"),
    }


# ---- EXECUTE -----------------------------------------------------------
def execute(plan_dict):
    """Apply the plan. Switching a MAVLink routing table is out of scope here;
    this records the decision, which is what the thesis can defend."""
    return (
        f"route MAVLink via {plan_dict['active']}"
        if plan_dict["active"]
        else "hold last known good; alert operator"
    )


def run_once(policy, log_path):
    raw = [monitor_link(n, c) for n, c in policy["links"].items()]
    scored = []
    for m in raw:
        s = dict(m)
        s["score"] = analyse(m, policy)
        scored.append(s)
    p = plan(scored, policy)
    action = execute(p)

    row = {
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "manager": MANAGER_KIND,
        **{f"{s['link']}_{k}": s[k] for s in scored for k in ("up", "score")},
        "active": p["active"],
        "control_allowed": p["control_allowed"],
        "action": action,
    }
    new = not os.path.exists(log_path)
    with open(log_path, "a", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(row))
        if new:
            w.writeheader()
        w.writerow(row)
    print(
        json.dumps(
            {
                "active": p["active"],
                "control_allowed": p["control_allowed"],
                "action": action,
                "scores": {s["link"]: s["score"] for s in scored},
            }
        )
    )
    return row


def main(argv=None):
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--config", default=None)
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--interval", type=float, default=2.0)
    ap.add_argument("--iterations", type=int, default=0, help="0 = forever")
    ap.add_argument("--log", default="mapek.csv")
    args = ap.parse_args(argv)

    policy = load_policy(args.config)
    if policy is None:
        return 0

    print(f"manager: {MANAGER_KIND}")
    if args.once:
        run_once(policy, args.log)
        return 0
    n = 0
    try:
        while args.iterations == 0 or n < args.iterations:
            run_once(policy, args.log)
            n += 1
            time.sleep(args.interval)
    except KeyboardInterrupt:
        print(f"\nstopped after {n} iterations")
    return 0


if __name__ == "__main__":
    sys.exit(main())
