# Flip logs: the estimator was inverted while the aircraft was level

Origin: SD card from the aircraft, `APM/LOGS/`, pulled 2026-12-29.
Raw `.BIN` files are **not committed** (4.5 GB total); this directory holds the
extract that carries the finding.

## The finding

At the moment throttle was applied, the accelerometer reported the airframe
flat and the attitude estimate reported it inverted:

| Log | Date | accel tilt from vertical | ATT estimate | motor 1 / 2 / 3 / 4 at the moment of tipping |
| --- | --- | --- | --- | --- |
| `00000009.BIN` | 2026-12-24 | **0.6 deg** | **137.5 deg** (roll 21.4, pitch 135.8) | — |
| `00000013.BIN` | 2026-12-29 | **1.4 deg** | **181.3 deg** (roll 13.3, pitch 180.8) | — |
| `00000015.BIN` | 2026-12-29 | **0.6 deg** | **144.7 deg** (roll 1.3, pitch 144.7) | 1933 / 1120 / 1248 / 1859 |

`ACC1` gives gravity directly: `AccX` and `AccY` are ~0 and `AccZ` is ~-10 m/s^2,
which is 1 g straight down the board's Z axis. That is a level, upright board.
The same instant, `ATT` reports pitch 145 to 181 degrees.

## Why that produces a flip

1. The estimator reports a ~150 degree error.
2. The controller commands the maximum correction it has: in `00000015` that is
   motors 1 and 4 to **1933 / 1859** and motors 2 and 3 to **1120** — a full
   pitch/roll correction.
3. On a level aircraft that command drives it over. Roll went 17.8 -> 28.1 deg
   as current rose 3.1 -> 9.7 A, then 2401 deg within 2 s.
4. The aircraft flips. The controller was not faulty; its input was.

## The probable cause, in the same log

```
3.30 s   AK09916: Reset Failed          <- the Pixhawk 2.4.8 internal compass
                                            failed to initialise at boot
9.32 s   A:R=0.01 P=0.03 Y=2.94 EKF=0   <- EKF not yet running
```

With `AHRS_EKF_TYPE 2` (EKF2) and `EK3_ENABLE 0`, and no yaw reference, the
estimator can settle on a wrong orientation and then trust it, because every
later accelerometer sample is interpreted in the wrong frame.

**Not reproduced / not claimed:** this extract does not prove the AK09916 fault
is present in every flip; it is present in the one log whose boot sequence was
read (`00000015`). The tilt-vs-estimate mismatch, however, is present in all
three logs that had a throttle event.

## File in this directory

* `estimator_vs_accel.csv` — 0.2 s samples from -2 s to +4 s around the first
  sample with motor output above 1300 us, for `00000015.BIN`. Columns: log,
  time relative to that sample (s), ATT roll/pitch (deg), ACC1 x/y/z (m/s^2),
  RCOU C1..C4 (us).

The other two logs could not be extracted here because each is over 1 GB and the
scan exceeded the tool timeout; their summary rows above come from direct reads
of `ATT`, `ACC1` and `RCOU`.
