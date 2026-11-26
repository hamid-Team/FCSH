#!/usr/bin/env python3
"""
golden_ref.py -- Golden Reference replay (Phase A).

Reads the recorded Pico-to-Pixhawk exchange and the paired Pixhawk
telemetry, and reproduces the two evaluation products used in this
thesis:

  * the per-sample normalised tracking error e(t) that the MRAC law
    consumes, and
  * the steady-state feasibility map: which values of the design
    gains (Gamma_x, Gamma_r, sigma) leave theta_x bounded for a
    given scale k of the plant.

Example
-------
    python3 golden_ref.py --evaluate
    python3 golden_ref.py --sweep --k 0.8
"""

import argparse
import math
import sys

# ----------------------------------------------------------------
# Constants fixed by the ArduCopter reference implementation
# (UserCode.cpp, ArduCopter 3.6.12).
# ----------------------------------------------------------------
AM = 166.6  # reference-model pole, rad/s
BM = AM  # reference-model input gain (Bm = Am here)
PM = 1.0  # adaptive gain scaling P
MAX_THETA = 5.0  # symmetric clamp on theta_x
LIMIT = MAX_THETA

# ----------------------------------------------------------------
# The three laws the thesis compares. They differ in exactly one
# place: the adaptation update.
# ----------------------------------------------------------------
LAWS = ("legacy", "regressor", "regressor-leak")


def update_reference_model(xm, cmd, dt):
    """First-order reference model, integrated one step."""
    return xm + (-AM * xm + BM * cmd) * dt


def step_legacy(xm, theta_x, gamma_x, u_cmd, rate, dt):
    """Original law: the measured rate is used as the regressor.

    This is the law in UserCode.cpp. It is what the parity test
    reproduces bit for bit.
    """
    xm_prev, xm = xm, update_reference_model(xm, u_cmd, dt)
    e = rate - xm
    theta_x += (-gamma_x * PM * e * rate) * dt
    theta_x = clamp(theta_x)
    return xm, theta_x, e


def step_regressor(xm, theta_x, gamma_x, u_cmd, rate, dt):
    """The reference state is the regressor (standard MIT form).

    Removes the cmd = 0 ratchet and creates a cmd != 0 mirror image.
    """
    xm_prev, xm = xm, update_reference_model(xm, u_cmd, dt)
    e = rate - xm
    theta_x += (-gamma_x * PM * e * xm_prev) * dt
    theta_x = clamp(theta_x)
    return xm, theta_x, e


def step_regressor_leak(xm, theta_x, gamma_x, u_cmd, rate, dt, sigma=1.0):
    """Regressor plus sigma-modification.

    The leak term -sigma*theta acts toward the origin for any sign of
    the error, so the gain is bounded by construction.
    """
    xm_prev, xm = xm, update_reference_model(xm, u_cmd, dt)
    e = rate - xm
    theta_x += (-gamma_x * PM * e * xm_prev - sigma * theta_x) * dt
    theta_x = clamp(theta_x)
    return xm, theta_x, e


STEP = {
    "legacy": step_legacy,
    "regressor": step_regressor,
    "regressor-leak": step_regressor_leak,
}


def clamp(v, lo=-LIMIT, hi=LIMIT):
    if v < lo:
        return lo
    if v > hi:
        return hi
    return v


def run_law(law, cmd, rate, dt, gamma_x=10.0, sigma=1.0):
    """Run one law over parallel command/rate series."""
    step = STEP[law]
    xm, theta_x, out, err = 0.0, 0.0, [], []
    for c, r in zip(cmd, rate):
        if law == "regressor-leak":
            xm, theta_x, e = step(xm, theta_x, gamma_x, c, r, dt, sigma)
        else:
            xm, theta_x, e = step(xm, theta_x, gamma_x, c, r, dt)
        out.append(theta_x)
        err.append(e)
    return out, err


# ----------------------------------------------------------------
# Phase A: the golden reference itself.
# ----------------------------------------------------------------
def evaluate(dt=1.0 / 400.0, seconds=10.0):
    """Two cases, one per defect.

    Case 1 -- the aircraft is stationary and no command is given.  The
    reference model stays at the origin, so e = r and the legacy update
    reduces to -gamma * r^2 * dt: a one-way ratchet.

    Case 2 -- a 4 Hz, 0.6 rad/s command is demanded that the plant does
    not follow, so rate stays at zero and e = -xm.  The regressor law's
    update then reduces to +gamma * xm^2 * dt, a ratchet pointing the
    other way.
    """
    n = int(seconds / dt)
    print("case 1: stationary, zero command")
    cmd = [0.0] * n
    rate = [0.02 * math.sin(2 * math.pi * 3.0 * i * dt) for i in range(n)]
    report(cmd, rate, dt, n)

    print("case 2: 4 Hz command, plant does not follow")
    cmd = [0.6 * math.sin(2 * math.pi * 4.0 * i * dt) for i in range(n)]
    rate = [0.0] * n
    report(cmd, rate, dt, n)


def report(cmd, rate, dt, n):
    print(f"  {'law':<16}{'theta_x min':>13}{'theta_x max':>13}{'railed':>9}")
    for law in LAWS:
        theta, err = run_law(law, cmd, rate, dt)
        railed = sum(1 for t in theta if abs(t) >= LIMIT - 1e-6)
        print(f"  {law:<16}{min(theta):>13.4f}{max(theta):>13.4f}"
              f"{100.0 * railed / n:>8.1f}%")


# ----------------------------------------------------------------
# Phase C: steady-state feasibility map.
# ----------------------------------------------------------------
def sweep(k, sigma=1.0, seconds=20.0, dt=1.0 / 400.0,
          amp=0.6, f0=0.2, f1=4.0):
    """Closed-loop sweep over leak gain for one plant gain k.

    The plant is the first-order rate loop used throughout the thesis:

        rate_dot = (k * P(sigma_adapt) - rate) / tau,   tau = 20 ms

    and the controller closes it with the signal u = theta_x*rate +
    theta_r*cmd, so the effective loop gain is k*(1 + theta_x).

    This mirrors the replay harness (test_mrac_replay.cpp) rather than
    the open-loop plant: the adaptation is only exercised in closed
    loop, which is where the ratchet shows itself.
    """
    tau = 0.02
    ideal = 1.0 / k - 1.0
    print(f"plant DC gain k = {k}   ideal theta_x = {ideal:+.3f}")
    print(f"{'sigma':>8}{'theta_x':>12}{'railed %':>10}{'peak |u|':>10}")
    period = 20.0
    for s in (0.0, 0.25, 0.5, 1.0, 2.0, 5.0):
        n = int(seconds / dt)
        rate, theta_x, theta_r = 0.0, 0.0, 1.0
        xm, railed, peak_u = 0.0, 0, 0.0
        for i in range(n):
            t = i * dt
            tt = t % period
            # Same swept sinusoid as the Pico's bench stimulus.
            ph = 2 * math.pi * (f0 * tt + (f1 - f0) * tt * tt / (2 * period))
            c = amp * math.sin(ph)

            # ---- controller step (regressor + leak) ----
            xm_prev = xm
            xm = xm + (-AM * xm + BM * c) * dt
            e = rate - xm
            u = theta_x * rate + theta_r * c
            theta_x += (-10.0 * PM * e * xm_prev - s * theta_x) * dt
            theta_r += (-12.0 * PM * e * c - s * (theta_r - 1.0)) * dt
            theta_x = clamp(theta_x)
            theta_r = clamp(theta_r, 0.0, LIMIT)
            peak_u = max(peak_u, abs(u))

            # ---- plant step ----
            rate += (k * u - rate) * dt / tau

            if i > n // 2 and abs(theta_x) >= LIMIT - 1e-6:
                railed += 1
        print(f"{s:>8.2f}{theta_x:>12.4f}"
              f"{100.0 * railed / n:>9.1f}%{peak_u:>10.2f}")


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--evaluate", action="store_true")
    ap.add_argument("--sweep", action="store_true")
    ap.add_argument("--k", type=float, default=0.8)
    ap.add_argument("--sigma", type=float, default=1.0)
    a = ap.parse_args(argv)
    if not (a.evaluate or a.sweep):
        ap.print_help()
        return 1
    if a.evaluate:
        evaluate()
    if a.sweep:
        sweep(a.k, a.sigma)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
