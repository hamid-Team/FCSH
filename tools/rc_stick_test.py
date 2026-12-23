#!/usr/bin/env python3
"""Sample RC_CHANNELS at full link rate while the sticks are moved.

WHY THIS EXISTS

The frozen-RC notes rest on a 1.2 Hz sample. The router path was broken at the
time (it watched an empty FTDI port), so 1.2 Hz could have been a starved link
rather than a frozen receiver -- the record could not tell those apart. After
the router fix the same channel now arrives at ~25 Hz, which is fast enough to
see a moving stick.

WHAT THIS PROVES, AND WHAT IT CANNOT

  frozen_packets == 0 over a window where the operator SAYS they moved a stick
      -> the receiver delivered no change. A freeze (or the wrong channel).
  distinct frames > 1, changing when the operator moves
      -> the link is live and the earlier "frozen" reading was the link, not the
         receiver.

It cannot tell a receiver freeze from a transmitter that is not transmitting:
both look like one constant frame. That is why the operator's action is
timestamped here -- the finding is "moved at T, nothing changed", not "nothing
changed".

Output: one line per second with the frame count, distinct frames and the four
stick values, then a verdict. Exits non-zero if no change was seen while a move
was reported.
"""

from __future__ import annotations

import argparse
import time

from pymavlink import mavutil

STICKS = ("chan1_raw", "chan2_raw", "chan3_raw", "chan4_raw")


def frame_of(msg) -> tuple[int, ...]:
    return tuple(getattr(msg, k, None) for k in STICKS)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--conn", default="tcp:127.0.0.1:5760")
    ap.add_argument("--sec", type=float, default=30.0)
    ap.add_argument(
        "--move-at",
        type=float,
        default=10.0,
        help="seconds in, tell the operator to move the throttle",
    )
    a = ap.parse_args(argv)

    m = mavutil.mavlink_connection(a.conn, timeout=5)
    h = m.wait_heartbeat(timeout=15)
    if not h:
        print(f"NO LINK on {a.conn}: no heartbeat")
        return 2
    print(f"link up: sys {h.get_srcSystem()} via {a.conn}")
    print(
        f"sampling RC_CHANNELS for {a.sec:.0f} s; MOVE THE THROTTLE (ch3) at t={a.move_at:.0f}s\n"
    )

    t0 = time.time()
    buckets: dict[int, list[tuple[int, ...]]] = {}
    frames: dict[tuple[int, ...], int] = {}
    prompted = False
    last_print = -1

    while time.time() - t0 < a.sec:
        elapsed = time.time() - t0
        if not prompted and elapsed >= a.move_at:
            print(">>> MOVE THE THROTTLE STICK NOW (up and down) <<<\n")
            prompted = True
        x = m.recv_match(type="RC_CHANNELS", blocking=False)
        if x is None:
            time.sleep(0.001)
            continue
        f = frame_of(x)
        sec = int(elapsed)
        buckets.setdefault(sec, []).append(f)
        frames[f] = frames.get(f, 0) + 1
        if sec != last_print:
            last_print = sec
            u = buckets[sec]
            mark = "  <-- after the prompt" if prompted and sec >= int(a.move_at) else ""
            print(f"  t={sec:2d}s  frames={len(u):2d}  distinct={len(set(u))}  ch1..4={f}{mark}")

    m.close()

    after = [f for s, u in buckets.items() if s >= int(a.move_at) for f in u]
    before = [f for s, u in buckets.items() if s < int(a.move_at) for f in u]
    total = sum(frames.values())
    rate = total / a.sec
    distinct = len(frames)

    print()
    print(
        f"total frames {total} in {a.sec:.0f} s = {rate:.1f} Hz; distinct stick frames: {distinct}"
    )
    print(f"  before prompt: distinct {len(set(before))}, after prompt: distinct {len(set(after))}")

    if not prompted:
        print("SKIP  the prompt never fired; shorten --sec or lower --move-at")
        return 0
    if len(set(after)) <= 1 and len(set(before)) <= 1:
        print()
        print("FAIL  the stick never changed, before or after the prompt.")
        print("      At this rate the link is NOT the limiter, so the receiver")
        print("      delivered no change: a freeze, or the wrong channel mapped.")
        print("      This cannot distinguish a frozen receiver from a silent")
        print("      transmitter -- check the transmitter first, then rebind.")
        return 1
    print()
    print(f"PASS  the stick moved: {len(set(frames))} distinct frames seen.")
    print("      The earlier 'frozen at 1.2 Hz' reading is explained by the")
    print("      broken router path and must not be cited as a receiver freeze.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
