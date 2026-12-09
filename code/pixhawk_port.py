"""Find the autopilot's serial port by identity, not by number.

`/dev/ttyACM0` is not stable. On this bench the Pico and the Pixhawk both
enumerate as ACM devices, and which one takes ACM0 depends on the order they
were plugged in or reset. A script that hard-codes `/dev/ttyACM0` worked all
through one session and then talked to the Pico, or to nothing, after a
re-plug.

The Pixhawk's USB descriptor is stable: ArduPilot writes its board name into
the product string, so udev creates

    /dev/serial/by-id/usb-ArduPilot_<board>_<serial>-if00

That path is what this module returns, falling back to a numbered port only
when there is exactly one candidate and no by-id entry exists.

Usage:
    from pixhawk_port import autopilot_port
    port = autopilot_port()          # or None
"""

import glob
import os

BY_ID = "/dev/serial/by-id"
ARDU_BY_ID = "usb-ArduPilot_"


def by_id_candidates():
    """Every /dev/serial/by-id entry whose product string says ArduPilot."""
    out = []
    for path in glob.glob(os.path.join(BY_ID, ARDU_BY_ID + "*-if00")):
        if os.path.exists(path):
            out.append(path)
    return sorted(out)


def numbered_candidates():
    return sorted(p for p in glob.glob("/dev/ttyACM*") if os.path.exists(p))


def autopilot_port(prefer=None):
    """Return the autopilot's port, or None if nothing plausible exists.

    Order of preference:
      1. an explicit `prefer`, if it exists;
      2. the first /dev/serial/by-id ArduPilot entry (stable across replugs);
      3. the only /dev/ttyACM* device, if there is exactly one;
      4. None -- never guess between two ACM devices.
    """
    if prefer and os.path.exists(prefer):
        return prefer

    candidates = by_id_candidates()
    if candidates:
        return candidates[0]

    numbered = numbered_candidates()
    if len(numbered) == 1:
        return numbered[0]

    return None


def describe():
    """A short human-readable answer for scripts that print where they looked."""
    p = autopilot_port()
    if p:
        return f"{p} (via by-id: {bool(by_id_candidates())})"
    if numbered_candidates():
        return (
            f"ambiguous: {len(numbered_candidates())} /dev/ttyACM* devices and "
            "no /dev/serial/by-id ArduPilot entry -- pass --device explicitly"
        )
    return "no candidate port found"
