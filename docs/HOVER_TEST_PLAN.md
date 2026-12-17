# Props-ON hover test — plan, hazards, and abort criteria

Status: **planned, NOT flown.** This document exists because a props-on hover
is the one genuinely dangerous test and its acceptance criteria must be agreed
before anything spins.

## Why this test

The only remaining unknown in the flight path is the **front-left channel of
the 4-in-1 ESC**, which on the flight logs dropped to idle while the other three
were commanded high, rolling the aircraft right-to-left. Every bench test since
(single-motor, props off) has been unable to reproduce it, because a props-off
motor draws almost no current and cannot show the fault. The one condition that
does load it is **all four motors under real thrust**. This test creates that
condition, briefly, with the aircraft restrained and every failure watched.

## Hard pre-conditions — ALL must hold, or no flight

| #   | Condition                                                                                                                                                    | How verified                                                           |
| --- | ------------------------------------------------------------------------------------------------------------------------------------------------------------ | ---------------------------------------------------------------------- |
| 1   | **Battery >= 4.10 V/cell** at rest (>= 12.3 V)                                                                                                               | `SYS_STATUS`; must be freshly charged                                  |
| 2   | **IMU healthy**                                                                                                                                              | EKF flags has attitude bit; level reads ~0; a hand tilt reads the tilt |
| 3   | **Pre-arm PASSES**                                                                                                                                           | `MAV_CMD_RUN_PREARM_CHECKS`, no `PreArm:` text                         |
| 4   | **Props on, all four, correct CW/CCW, curved side up, nuts firm**                                                                                            | physical check, per arm                                                |
| 5   | **Four-corner map + spin directions re-verified** (props OFF first)                                                                                          | `DO_MOTOR_TEST` 1..4                                                   |
| 6   | **RC sticks live over a 30 s window**                                                                                                                        | channel 3 sweeps 1000..2000                                            |
| 7   | **Aircraft restrained** — strapped to a bench/table that cannot move, OR an operator holding the frame firmly with a clear hold-down point                   | physical                                                               |
| 8   | **No people within 2 m; pilot's hand on the transmitter the whole time**                                                                                     | physical                                                               |
| 9   | **Acceptance of the no-failsafe risk** — `FS_THR_ENABLE = 0` (c29); a frozen link means no automatic stop; the ONLY stop is disarming or pulling the battery | signed off by the operator                                             |

If any one of 1–9 fails, the test does not run.

## The known hazards, stated

- **No radio failsafe.** If the RC link freezes (recurring, c26) the aircraft
  keeps whatever throttle it last had. Mitigation: the aircraft is restrained
  and the _bench_ limits it; the operator holds the transmitter; a second person
  is ready to pull the battery. This is the residual risk the operator accepts.
- **Front-left may drop.** That is what we are testing. With the aircraft
  restrained it should tilt, not fly away — but a tilting frame with props on can
  strike the restraint or ground. Restraint must allow tilt without prop contact.
- **Battery sag** to the 10.2 V critical threshold triggers Land; at 4.10 V start
  and a 3-second test this should not occur, but watch it.

## Procedure (brief, low)

1. Charge to >= 12.3 V. Re-verify pre-conditions 1–9 above.
2. Props **off**: run the four-corner test; confirm 1->FR, 2->RL, 3->FL, 4->RR and
   correct spin. Props **on**: confirm CW/CCW and curved-up.
3. Aircraft **restrained**. Open the modern GCS; tick nothing (SIM off). Confirm
   **real attitude** on the ADI — tilt the frame gently and see it move.
4. Arm (throttle down, switch solid). Confirm **ARMED** and real attitude.
5. **Raise throttle slowly to just above lift** (~35-45%; MOT_THST_HOVER reads
   0.272 but real hover will be higher on this frame). Hold **1-2 seconds only**.
6. **Watch the M4 (front-left) bar vs M1-M3.** Success = M4 tracks the others and
   the frame lifts roughly level. Failure = M4 stays at idle/~1120 while the
   others climb, and the frame rolls left — that reproduces the fault.
7. **Lower throttle to zero. Disarm.**
8. Read the flight log (SD card or the GCS recorder CSV) for the per-motor
   outputs during the hold.

## Abort criteria — stop immediately if ANY occur

- Frame **tilts more than ~15 deg** -> throttle to zero, then disarm.
- **M4 bar falls to idle** while others are high -> throttle to zero, disarm.
- Any **unexpected bounce, oscillation, or drift toward a person/obstacle** -> cut throttle.
- **Battery below 10.8 V** -> cut throttle, land, stop.
- **Loss of stick response** (frozen link) -> disarm, then pull the battery.
- Anything that feels wrong -> cut throttle first, ask questions after.

## What each outcome means

| Outcome                            | Conclusion                                             | Next                                                                               |
| ---------------------------------- | ------------------------------------------------------ | ---------------------------------------------------------------------------------- |
| M4 tracks M1-M3, frame lifts level | front-left fault NOT present when restrained           | a slightly longer low hover in a clear area; still no failsafe, keep it held/brief |
| M4 drops to idle, frame rolls left | the front-left ESC channel is confirmed bad under load | replace the 4-in-1 ESC (already the standing recommendation)                       |
| Other anomaly                      | log it                                                 | diagnose from the log before any repeat                                            |

## After the test, regardless of outcome

- Record the result in OPEN_WORK.md with the measured per-motor numbers.
- If it flew level: the remaining flight blocker is the **radio** (frozen frame +
  no failsafe) — that must be fixed before any free flight.
- If it flipped: the ESC replacement is confirmed necessary.

## Standing safety facts this plan rests on

- `FS_THR_ENABLE = 0` (no throttle failsafe), `FENCE_ENABLE = 0` — c27/c29.
- `BATT_LOW_VOLT = 10.8`, `BATT_CRT_VOLT = 10.2` (Land), charged pack required.
- `ANGLE_MAX = 4500` (45 deg) — a large tilt is allowed before self-limiting.
- IMU verified working 2026-12-17 (c31); pre-arm passes.
