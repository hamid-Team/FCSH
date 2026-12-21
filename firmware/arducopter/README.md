# Aircraft-side patch: diagnostics as NAMED_VALUE_FLOAT at 1 Hz

## The problem this fixes

Measured on the aircraft on 2026-12-21, with the firmware running at the time:

```
total telemetry   215 msg/s
STATUSTEXT         83 msg/s   (all sysid 1/1)
  'MRAC:cmd=...', 'CMP:n=2 [KK] ...', 'B:11.62V 0.11A 98%',
  'M:arm=0 spool=1', 'A:R=... EKF=1', 'RNG:0.18m OK'
```

The diagnostic panel emits its readings as `STATUSTEXT` -- human-readable
strings. On a bench link that is harmless; on a cellular link it is not. Three
measured consequences:

* a full parameter download is **831 values** and did not complete: **814 in
  150 s**, because the text crowded out `PARAM_VALUE` on a 50 ms round trip;
* the GCS then showed `0`, `265`, `601` parameters on successive attempts --
  partial downloads at different cut-offs, which looked like read failures;
* every command sent over LTE queued behind text that carries no command.

It also contradicts this project's own argument that a cellular link carries
low-rate telemetry. 83 msg/s of strings is neither low-rate nor telemetry.

## The patch

`UserCodeDiag.cpp` replaces the textual panel with **`NAMED_VALUE_FLOAT`** --
a standard MAVLink message, so no custom dialect and no regenerated headers are
needed -- at **one fixed rate of 1 Hz**:

| name | meaning |
|---|---|
| `roll`, `pitch`, `yaw` | attitude, radians (as `ATTITUDE` carries it) |
| `ekfok` | estimator healthy, 1 or 0 |
| `volt`, `amps`, `battpct` | battery |
| `rngm` | rangefinder distance in m, -1 when not healthy |
| `cmpn`, `cmpmg` | compass count and field of the first healthy instance |
| `armed`, `spool` | motor state |

Twelve values per second, one per message, no strings.

Textual events remain possible through `diag_event(code, fmt, ...)`, which is
**rate-limited per event code to once every 10 s**, so a persistent fault cannot
become a flood. The low-battery warning in `userhook_FastLoop` is unchanged: it
fires at most every 2 s and only below threshold.

## Status: written and syntax-checked, NOT flashed

**This has not been built into the aircraft.** The Pixhawk's USB port does not
enumerate (recorded in NOTES/OPEN_WORK.md), so no firmware can be uploaded to it.

What was verified:

* every API the file calls was checked against this source tree with its exact
  signature: `GCS::send_named_float`, `ahrs.roll/pitch/yaw`, `battery.voltage/
  current_amps/capacity_remaining_pct`, `motors->armed/get_desired_spool_state`,
  `compass.get_count/get_field/healthy`, `rangefinder.get_backend`;
* the file compiles (`g++ -fsyntax-only`) against faithful stubs of those types;
* **one real bug was found and fixed that way**: `gcs()` is a member of
  `Copter`, not a free function, so a file-scope helper could not call it. The
  GCS is now passed in explicitly.

## How to apply, when the board can take firmware

1. Put `UserCodeDiag.cpp` in `ArduCopter/`.
2. Add to `ArduCopter/Copter.h`, next to the other UserCode declarations:
   ```cpp
   void diag_report();
   void diag_event(uint8_t code, const char *fmt, ...);
   ```
3. Enable `USERHOOK_50HZLOOP` for `UserCodeDiag.cpp` **and disable the
   `userhook_50Hz` in `UserCode.cpp`**, so exactly one reporter runs.
4. Build and flash, then measure:
   ```bash
   python3 - <<'PY'
   # count STATUSTEXT per second -- it must fall to near zero
   PY
   ```
   Acceptance: `STATUSTEXT` below 2/s, `NAMED_VALUE_FLOAT` about 12/s, and a full
   parameter download completing in well under 30 s.
