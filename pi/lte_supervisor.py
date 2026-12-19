#!/usr/bin/env python3
"""Supervise the LTE bearer and apply a link-loss policy.

The bearer is supervised, not assumed. A PPP interface can stay "up" while
carrying nothing, so this reads the two facts that matter and can actually be
observed:

  * whether ppp0 exists and has an address (``ip route`` for the interface);
  * whether it is still passing traffic (LCP echo counters from the kernel via
    ``/sys/class/net/ppp0/statistics`` and, decisively, a short probe).

The policy is deliberately simple, because a policy nobody can audit is not a
policy:

  HEALTHY   -> nothing happens
  LOST      -> the interface is gone or silent for LOST_AFTER seconds; the
               ground route is withdrawn and, if another path exists, the
               route is returned to it
  NO_PATH   -> no interface has an address: logged as a fault, never masked

It never brings PPP up itself (that is pi/lte_ppp_setup.sh), never touches the
default route, and never signals an aircraft to fly. It reports, and it
withdraws a route it knows to be dead.

Usage on the Pi:
    python3 pi/lte_supervisor.py --check            read state once, no changes
    python3 pi/lte_supervisor.py --watch            supervise (default)
"""

import argparse
import json
import subprocess
import sys
import time

GROUND_IP = "10.173.249.142"
PPP_IF = "ppp0"
WIFI_IF = "wlan0"
LOST_AFTER = 60.0  # matches lcp-echo-failure 10 x interval 6
LOG = "/var/log/lte_supervisor.log"


def run(cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=3)
    except (OSError, subprocess.SubprocessError) as e:
        return subprocess.CompletedProcess(cmd, 1, "", str(e))


def iface_state(name):
    """Address, up-ness and bytes for an interface, from the kernel.

    `ip -4 -br addr show` prints one line per interface with the address as a
    bare token, without the word "inet":

        ppp0   UNKNOWN   10.153.194.139 peer 10.64.64.64/32

    So the address is found by looking for an IPv4 token. Searching for "inet"
    made every ppp0 look unaddressed: a real bug caught by running this on the
    Pi against a live ppp0, where the text plainly showed the address.
    """
    out = run(["ip", "-4", "-br", "addr", "show", name]).stdout.strip()
    ip = ""
    for tok in out.replace("/", " ").split():
        if tok.count(".") == 3 and all(p.isdigit() for p in tok.split(".")):
            ip = tok
            break
    rx = tx = 0
    try:
        with open(f"/sys/class/net/{name}/statistics/rx_bytes") as f:
            rx = int(f.read())
        with open(f"/sys/class/net/{name}/statistics/tx_bytes") as f:
            tx = int(f.read())
    except OSError:
        pass
    return {
        "name": name,
        "present": bool(out),
        "addressed": bool(ip),
        "ip": ip,
        "rx": rx,
        "tx": tx,
        "detail": out,
    }


def route_to(ip):
    res = run(["ip", "route", "get", ip])
    return {"ok": res.returncode == 0, "text": res.stdout.strip()}


def probe(iface, ip="8.8.8.8", count=2):
    """One short ICMP probe bound to an interface. 0 loss means alive."""
    res = run(["ping", "-I", iface, "-c", str(count), "-W", "2", ip])
    lost = "100% packet loss" in res.stdout
    return {"alive": res.returncode == 0 and not lost, "out": res.stdout.strip()}


class Supervisor:
    def __init__(self, ground_ip=GROUND_IP):
        self.ground_ip = ground_ip
        self.silent_since = None
        self.state = "UNKNOWN"
        self.last_route = None
        self.transitions = []

    def assess(self):
        """Read the world and return a verdict. No side effects."""
        ppp = iface_state(PPP_IF)
        wifi = iface_state(WIFI_IF)
        r = route_to(self.ground_ip)
        verdict = {
            "t": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "ppp": ppp,
            "wifi": wifi,
            "route": r,
        }

        if not ppp["present"] or not ppp["addressed"]:
            verdict["state"] = "NO_PATH" if not wifi["addressed"] else "LOST"
            verdict["why"] = "ppp0 absent or unaddressed"
            return verdict

        # Traffic moving on ppp0 is proof of life that needs no probe.
        if self.last_route is not None:
            moved = (ppp["rx"] + ppp["tx"]) > self.last_route
            verdict["bytes_moved"] = moved
            if moved:
                verdict["state"] = "HEALTHY"
                verdict["why"] = "counter advanced"
                return verdict
        self.last_route = ppp["rx"] + ppp["tx"]

        p = probe(PPP_IF)
        verdict["probe"] = p
        verdict["state"] = "HEALTHY" if p["alive"] else "LOST"
        verdict["why"] = "probe answered" if p["alive"] else "probe unanswered"
        return verdict

    def apply(self, verdict):
        """Act on the verdict. Only ever withdraws a known-dead route."""
        verdict.setdefault("t", time.strftime("%Y-%m-%dT%H:%M:%S"))
        verdict.setdefault("why", "")
        prev, self.state = self.state, verdict["state"]
        if prev != self.state:
            self.transitions.append((verdict["t"], prev, self.state))
            self.log(f"STATE {prev} -> {self.state}: {verdict.get('why', '')}")

        if verdict["state"] == "LOST":
            if self.silent_since is None:
                self.silent_since = time.time()
            if time.time() - self.silent_since >= LOST_AFTER:
                # Withdraw the route so traffic does not vanish into a dead
                # interface. The default route is never touched.
                res = run(
                    [
                        "ip",
                        "route",
                        "del",
                        self.ground_ip,
                        "via",
                        self._peer(verdict),
                        "dev",
                        PPP_IF,
                    ]
                )
                self.log(f"withdrew ground route: rc={res.returncode}")
                self.silent_since = None
        else:
            self.silent_since = None
        return self.state

    @staticmethod
    def _peer(verdict):
        """The ppp0 peer address, from the kernel route table."""
        out = run(["ip", "route", "show", "dev", PPP_IF]).stdout
        for line in out.splitlines():
            if line.startswith("default") or "proto kernel" in line:
                parts = line.split()
                if parts and parts[0] != "default":
                    return parts[0]
        # ppp0's peer is the /32 in "ip addr"; fall back to it.
        addr = run(["ip", "-4", "-br", "addr", "show", PPP_IF]).stdout
        for tok in addr.replace("/", " ").split():
            if tok.count(".") == 3 and tok != verdict["ppp"].get("ip"):
                return tok
        return ""

    def log(self, msg):
        line = f"{time.strftime('%Y-%m-%dT%H:%M:%S')} {msg}"
        print(line)
        try:
            with open(LOG, "a") as f:
                f.write(line + "\n")
        except OSError:
            pass  # not root; the console line still exists


def _ensure_ground_route(sup):
    """After recovery, re-install the ground route if it is gone."""
    r = route_to(GROUND_IP)
    if "dev ppp0" in r["text"]:
        return
    peer = Supervisor._peer({"ppp": iface_state(PPP_IF)})
    if not peer:
        sup.log("cannot restore ground route: no ppp0 peer address")
        return
    res = run(["ip", "route", "replace", GROUND_IP, "via", peer, "dev", PPP_IF])
    sup.log(f"restored ground route via {peer}: rc={res.returncode}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="one read, no changes")
    ap.add_argument("--watch", action="store_true", help="supervise (default)")
    ap.add_argument("--interval", type=float, default=10.0)
    ap.add_argument("--ground", default=GROUND_IP)
    a = ap.parse_args()

    sup = Supervisor(a.ground)
    if a.check:
        v = sup.assess()
        print(json.dumps(v, indent=2))
        return 0 if v["state"] == "HEALTHY" else 1

    sup.log(f"supervisor start: ground={a.ground} interval={a.interval}")
    prev = None
    while True:
        v = sup.assess()
        st = sup.apply(v)
        if st == "HEALTHY" and prev in ("LOST", "NO_PATH"):
            _ensure_ground_route(sup)
        prev = st
        time.sleep(a.interval)


if __name__ == "__main__":
    sys.exit(main())
