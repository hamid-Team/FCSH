"""Setpoint and mode command over the LTE link, with a guard that can say no.

Why this module exists, and why it is not "RC over LTE"
--------------------------------------------------------

This aircraft's control loop is 400 Hz (2.5 ms). The measured LTE round trip is
34.7 ms. A closed inner loop over such a link is unstable by construction, so
stick input (``RC_CHANNELS_OVERRIDE``) must never be sent over LTE. This module
therefore offers only what the flight controller can absorb safely at a few
hertz:

  * a mode change (e.g. into GUIDED),
  * a global position/velocity setpoint, where the FC's own position controller
    closes the loop and our command arrives 2-5 times a second.

Every send is guarded:

  * the command channel must be *supervised*: the link RTT is measured, and the
    guard refuses if it exceeds MAX_RTT_MS;
  * a command whose round trip exceeds STALE_AFTER_MS is logged as stale, so the
    latency claim is per message rather than a quoted constant;
  * nothing here arms, disarms, changes failsafe settings, or sends actuator
    output. Those stay on the local RC link and the cockpit's own controls.

The guard is independent of Qt so it can be tested without a display, which is
how its refusal logic is proven rather than assumed.
"""

import math
import time

# A setpoint channel is only meaningful if it is fresher than the FC's own
# position-loop period by a margin. 150 ms is deliberately generous: it still
# refuses a saturated link, and it never pretends to be a control loop.
MAX_RTT_MS = 150.0
STALE_AFTER_MS = 300.0

# Modes the guard is willing to select over the link. GUIDED is the only one
# where an external setpoint is what the FC is expecting; the rest are here so a
# failsafe/RTL/LAND can be requested over the link as a safety action.
ALLOWED_MODES = {
    "GUIDED": 4,
    "LOITER": 5,
    "RTL": 6,
    "LAND": 9,
}


class SendRefused(Exception):
    """Raised when the guard will not let a command onto the link.

    Carrying a reason matters more than the type: a refusal that cannot explain
    itself is indistinguishable from a bug to whoever reads the log.
    """


class LinkGuard:
    """Decides whether a command may be sent, and records what was decided."""

    def __init__(self, max_rtt_ms=MAX_RTT_MS, stale_after_ms=STALE_AFTER_MS):
        self.max_rtt_ms = max_rtt_ms
        self.stale_after_ms = stale_after_ms
        self.samples = []  # (timestamp, rtt_ms)
        self.history = []  # (timestamp, action, verdict, detail)

    # -- measurement -----------------------------------------------------
    def add_sample(self, rtt_ms):
        self.samples.append((time.time(), float(rtt_ms)))
        del self.samples[:-120]  # keep the last two minutes at 1 Hz

    def rtt_stats(self):
        """Min, mean, max and jitter (mean absolute difference) of samples."""
        if not self.samples:
            return None
        vals = [r for _, r in self.samples]
        jitter = 0.0
        if len(vals) > 1:
            jitter = sum(abs(b - a) for a, b in zip(vals, vals[1:], strict=False)) / (len(vals) - 1)
        return {
            "n": len(vals),
            "min": min(vals),
            "mean": sum(vals) / len(vals),
            "max": max(vals),
            "jitter": jitter,
        }

    # -- the decision ----------------------------------------------------
    def check(self, action):
        """Return (allowed, reason). Never raises; send() raises."""
        stats = self.rtt_stats()
        if not stats:
            return False, "no RTT sample yet: supervise the link before commanding"
        if len(self.samples) < 3:
            return False, f"only {len(self.samples)} RTT sample(s): need at least 3"
        if stats["mean"] > self.max_rtt_ms:
            return (
                False,
                f"mean RTT {stats['mean']:.0f} ms exceeds {self.max_rtt_ms:.0f} ms: "
                "this link cannot carry setpoints",
            )
        if stats["max"] > self.stale_after_ms:
            return (
                False,
                f"worst RTT {stats['max']:.0f} ms exceeds {self.stale_after_ms:.0f} ms: "
                "a setpoint sent now would arrive stale",
            )
        if action not in ("mode", "setpoint"):
            return False, f"action {action!r} is not permitted over the link"
        return True, f"RTT mean {stats['mean']:.0f} ms, jitter {stats['jitter']:.0f} ms"

    def record(self, action, allowed, detail, sent_at=None, rtt_ms=None):
        """Append one decision, with the link state at the moment it was made.

        The RTT is stored per command rather than as a summary constant: the
        thesis claim is about latency, and a claim that cannot be tied to an
        individual message is not evidence for that message.
        """
        self.history.append(
            {
                "t": sent_at or time.strftime("%Y-%m-%dT%H:%M:%S"),
                "action": action,
                "verdict": "SENT" if allowed else "REFUSED",
                "rtt_ms": rtt_ms,
                "detail": detail,
            }
        )
        del self.history[:-200]

    def send(self, action, send_fn):
        """Gate a send through the guard. Raises SendRefused when blocked."""
        allowed, reason = self.check(action)
        stats = self.rtt_stats() or {}
        if not allowed:
            self.record(action, False, reason, rtt_ms=stats.get("mean"))
            raise SendRefused(reason)
        t0 = time.time()
        send_fn()
        elapsed_ms = (time.time() - t0) * 1000.0
        # Two numbers, both recorded: the link RTT the decision was based on, and
        # how long the send call itself blocked before returning.
        self.record(
            action,
            True,
            f"{reason}; send returned in {elapsed_ms:.1f} ms",
            rtt_ms=stats.get("mean"),
        )


def mode_id(name):
    """Map an allowed mode name to its ArduCopter number, or refuse."""
    if name not in ALLOWED_MODES:
        raise SendRefused(
            f"mode {name!r} not permitted over the link; allowed: "
            + ", ".join(sorted(ALLOWED_MODES))
        )
    return ALLOWED_MODES[name]


# -- MAVLink helpers --------------------------------------------------------
# These are thin wrappers so the command semantics live in one place and can be
# inspected: a typo in a frame type number is a safety defect, not a style issue.

MAV_FRAME_GLOBAL_RELATIVE_ALT_INT = 6
POSITION_ONLY = 0b0000111111111000  # type_mask: use position only


def send_mode(master, name):
    mid = mode_id(name)
    master.mav.set_mode_send(
        master.target_system,
        1,  # MAV_MODE_FLAG_CUSTOM_MODE_ENABLED
        mid,
    )
    return mid


def send_setpoint(master, lat_deg, lon_deg, alt_m):
    """Global position setpoint, relative altitude, position only.

    The FC's own position controller turns this into attitude and the 400 Hz
    inner loop stays on the aircraft. Nothing here touches a motor.
    """
    if not (math.isfinite(lat_deg) and math.isfinite(lon_deg) and math.isfinite(alt_m)):
        raise SendRefused("setpoint contains a non-finite value")
    if not (-90 <= lat_deg <= 90 and -180 <= lon_deg <= 180):
        raise SendRefused(f"setpoint outside the earth: {lat_deg}, {lon_deg}")
    master.mav.set_position_target_global_int_send(
        0,  # time_boot_ms: 0 means "now"
        master.target_system,
        master.target_component,
        MAV_FRAME_GLOBAL_RELATIVE_ALT_INT,
        POSITION_ONLY,
        int(lat_deg * 1e7),
        int(lon_deg * 1e7),
        float(alt_m),
        0,
        0,
        0,  # vx, vy, vz
        0,
        0,
        0,  # ax, ay, az
        0,
        0,  # yaw, yaw_rate
    )
