"""Policy for changing flight parameters over the LTE link.

Why a policy module rather than a whitelist inside a dialog
-----------------------------------------------------------
A parameter editor is a remote write into an aircraft. Two things must be true
and both must be checkable without a GUI:

1. **Only safe parameters may be written.** Motor mapping, frame geometry,
   sensor calibration and attitude orientation are excluded: a wrong value
   there does not degrade the aircraft, it makes it unflyable, and over a link
   with 34.7 ms round trip and occasional loss there is no way to notice before
   the aircraft is next armed.

2. **A write is not done until it is read back.** This firmware silently ignores
   a PARAM_SET sent as REAL32 (thesis Ch. 17): the call returns success, the
   parameter keeps its old value, and no echo arrives. An editor that reports
   "Sent" is therefore lying unless it re-reads the value and compares. That is
   the single most important behaviour here, and it is why the setter takes a
   read function rather than being given a connection.

The interface follows Mission Planner's parameter table (a flat editable list),
with the read-back confirmation that MAVProxy (`param set` prints the aircraft's
value before the prompt) and QGroundControl (`FactMetaData` confirmation) use.
"""

import math

# Writable families. A name must match one of these prefixes to be writable.
# Each entry says why the family is safe to change remotely.
WRITABLE_PREFIXES = {
    "FS_THR_": "radio failsafe thresholds",
    "FS_GCS_": "ground-station failsafe",
    "FENCE_": "geofence enable/action/radius/alt",
    "RTL_": "return-to-launch altitude and speed",
    "LAND_": "landing speed and descent",
    "WPNAV_": "waypoint navigation speed and acceleration",
    "LOIT_": "loiter speed and radius",
    "PILOT_": "pilot speed and acceleration limits",
    "ANGLE_": "attitude and rate limits",
    "ACRO_": "acro rates (flight tuning, reversible)",
    "ATC_RAT_": "rate-loop gains (tuning)",
    "ATC_ANG_": "angle-loop gains (tuning)",
    "MOT_THST_": "thrust hover and exponent (tuning)",
    "MOT_SPIN_": "motor idle and minimum spin (tuning)",
    "BATT_LOW_": "battery failsafe thresholds",
    "BATT_CRT_": "battery critical thresholds",
    "BATT_FS_": "battery failsafe actions",
    "GND_": "ground-effect and takeoff parameters",
    "THR_": "throttle limits",
    "CH7_": "RC auxiliary switch function",
    "CH8_": "RC auxiliary switch function",
    "SR0_": "stream rates",
    "SR1_": "stream rates",
    "SR2_": "stream rates",
    "SR3_": "stream rates",
    "SR4_": "stream rates",
    "SR5_": "stream rates",
}

# Never writable, even if a prefix above would match. These are the families
# where a remote mistake is unrecoverable or invisible before the next arm.
FORBIDDEN_PREFIXES = {
    "SERVO": "motor/actuator function mapping: wrong values invert or swap motors",
    "MOT_PWM_": "ESC pulse widths: outside the ESC's range the motors stop or saturate",
    "FRAME_": "frame class and type: changes the mixer, making the aircraft unflyable",
    "INS_": "inertial calibration and orientation: a wrong value is a wrong horizon",
    "COMPASS_": "compass calibration: a wrong value is a wrong heading",
    "EK2_": "estimator selection: can disable the only healthy IMU",
    "EK3_": "estimator selection: can disable the only healthy IMU",
    "BATT_VOLT_MULT": "power-module calibration: wrong calibration hides a failing pack",
    "BATT_AMP_": "power-module calibration: wrong calibration hides current collapse",
    "SERIAL": "serial port protocol and baud: can kill the very link used to fix it",
    "RC1_": "receiver calibration endpoints",
    "RC2_": "receiver calibration endpoints",
    "RC3_": "receiver calibration endpoints",
    "RC4_": "receiver calibration endpoints",
    "RC5_": "receiver calibration endpoints",
    "AHRS_ORIENT": "board orientation: a wrong value is a wrong horizon",
}

# A value that is obviously wrong regardless of family.
ABSURD = [
    (name, why)
    for name, why in FORBIDDEN_PREFIXES.items()
    if name.endswith("_") or not name.endswith(("MULT", "ORIENT"))
]


class WriteRefused(Exception):
    """The policy or the read-back stopped the write."""


def family_reason(name):
    """Return (allowed, reason) for a parameter name.

    Forbidden rules are checked first, so a forbidden name that happens to
    share a writable prefix is still refused.
    """
    up = name.upper()
    for pref, why in FORBIDDEN_PREFIXES.items():
        if up.startswith(pref):
            return False, f"refused: {pref}* is {why}"
    for pref, why in WRITABLE_PREFIXES.items():
        if up.startswith(pref):
            return True, f"allowed: {pref}* is {why}"
    return False, "refused: not in the writable list (read-only over LTE)"


def check_value(name, value):
    """Reject values that cannot be right for any parameter."""
    if not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        raise WriteRefused(f"{name}: value must be a finite number, got {value!r}")
    return float(value)


def write_verified(name, value, set_fn, read_fn, tolerance=0.5, attempts=3):
    """Write a parameter and prove it took effect.

    set_fn(name, value) sends the write; read_fn(name) returns the aircraft's
    current value or None. The value is re-read until it matches within
    `tolerance` percent, or the attempts run out, in which case WriteRefused is
    raised with the last value seen -- because "written" without a read-back is
    exactly the failure this project recorded as a silently ignored PARAM_SET.
    """
    allowed, why = family_reason(name)
    if not allowed:
        raise WriteRefused(why)
    target = check_value(name, value)

    for _attempt in range(attempts):
        set_fn(name, target)
        seen = read_fn(name)
        if seen is None:
            continue
        if _close(seen, target, tolerance):
            return seen
        # Keep trying: a REAL32 write is silently dropped by this firmware, and
        # the caller may be retrying with the correct type.
    raise WriteRefused(
        f"{name}: aircraft reports {seen!r}, expected {target:g} "
        f"after {attempts} attempt(s) -- the write did not take effect"
    )


def _close(a, b, tolerance_percent):
    try:
        a, b = float(a), float(b)
    except (TypeError, ValueError):
        return False
    if a == b:
        return True
    scale = max(abs(a), abs(b), 1e-6)
    return abs(a - b) / scale * 100.0 <= tolerance_percent
