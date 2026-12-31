# Props-ON hover test — plan, hazards, and abort criteria

Status: **planned, NOT flown.** This document exists because a props-on hover
is the one genuinely dangerous test and its acceptance criteria must be agreed
before anything spins.

**Revised 2026-12-23** to match the aircraft as it now is. Two entries were
stale: the receiver has been replaced, and the failsafe is no longer disabled.
Every change below carries the measurement behind it.

## Why this test

The only remaining unknown in the flight path is the **front-left ESC**, which
on the flight logs dropped to idle while the other three
were commanded high, rolling the aircraft right-to-left. Every bench test since
(single-motor, props off) has been unable to reproduce it, because a props-off
motor draws almost no current and cannot show the fault. The one condition that
does load it is **all four motors under real thrust**. This test creates that
condition, briefly, with the aircraft restrained and every failure watched.

## Hard pre-conditions — ALL must hold, or no flight

| #   | Condition                                                                                                                                  | How verified                                                              |
| --- | ------------------------------------------------------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------- |
| 1   | **Battery fully charged and balanced, charger reporting DONE** | `SYS_STATUS` plus the charger and the balance lead. **Corrected 2026-12-29: this pack reads 11.9 V (3.97 V/cell) when FULL.** A 3S pack is not obliged to reach 4.20 V/cell; treating 12.3 V as the gate wrongly reported a full pack as uncharged and blocked the test repeatedly. The test is balance and stability (cells within ~10 mV), not a voltage target. Measured 2026-12-23 balance: 3.838/3.840/3.841 V, spread 3 mV |
| 2   | **IMU healthy** — `SYS_STATUS` bits 1 (gyro) and 2 (accel)                                                                                 | measured 2026-12-23: gyro/accel/mag/battery healthy, `ATTITUDE` producing |
| 3   | **Pre-arm PASSES**                                                                                                                         | `MAV_CMD_RUN_PREARM_CHECKS`, no `PreArm:` text                            |
| 4   | **Props on, all four, correct CW/CCW, curved side up, nuts firm, retainers fitted**                                                        | physical check, per arm                                                   |
| 5   | **Four-corner map + spin re-verified** (props OFF first); `seq=0` does not exist on 3.6.12                                                 | `DO_MOTOR_TEST` `seq=1..4`                                                |
| 6   | **RC sticks live** — replacement receiver, 2026-12-23                                                                                      | 20 of 20 distinct frames, ch3 1002..1995                                  |
| 7   | **Aircraft FREE to tilt** — *not* rigidly clamped (measured 2026-12-24: a rigid restraint is what makes it roll) | physical |
| 8   | **No people within 2 m; pilot's hand on the transmitter the whole time**                                                                   | physical                                                                  |
| 9   | **Failsafe state understood** — `FS_THR_ENABLE = 1`, `FS_THR_VALUE = 975`. Fires below 975; does NOT fire on a freeze above it             | operator sign-off                                                         |

If any one of 1–9 fails, the test does not run.

### RESTRAINT: corrected 2026-12-24 — rigid clamping is forbidden

The plan originally required the aircraft to be **strapped to a bench that cannot
move**. Six flips later, the measurement shows that requirement is itself the
defect:

| Configuration | Throttle | Props | Result |
|---|---|---|---|
| free, on a bench | up to **1535** | **OFF** | **stable for 148 s**, pitch span **0.1 deg** |
| **rigidly restrained** | ~1040 | **ON** | **tipped, every time** (six logs) |

A quadcopter cannot hold attitude while it is clamped. Its correction authority
becomes torque against the straps instead of motion of the airframe, and the frame
rolls. **Every flip in this project happened in a configuration that could not
have hovered.**

The hover must therefore be **free**: level ground, open space, able to tilt and
rise, for one to two seconds. The original restraint protected people, and it
does — but it also guarantees failure, so the test belongs where nothing needs
restraining: outdoors, clear of people and obstacles.

## On condition 1 — this gate is right, and it was wrongly called unreachable

The record said the pack "charges to 3.93 V/cell, not 4.20 V, so the 12.3 V gate is
unreachable". Corrected 2026-12-23: the balance lead reads **3.838 / 3.840 /
3.841 V** (spread **3 mV**) with the charger at **72 % and still charging**. That is
a healthy, balanced pack part way up its curve, not one that cannot be charged.
The gate needs no change; the pack needs to finish charging.

**Do not lower this gate to make the test start.** A 3S LiPo at 11.1 V holds about
a tenth of its energy, and hover load would take it through `BATT_LOW_VOLT` in
seconds — ending the test at a moment nobody chose and masking the very fault it
is meant to find.

## The known hazards, stated

- **No radio failsafe above 975 us.** If the RC link freezes (recurring, c26)
  the aircraft keeps whatever throttle it last had, because `FS_THR_VALUE 975`
  only fires below that. Mitigation: the aircraft is free and the _brief hold_
  limits it; the operator holds the transmitter; a second person is ready to
  pull the battery. This is the residual risk the operator accepts.
- **Front-left may drop.** That is what we are testing. With the aircraft
  restrained it should tilt, not fly away — but a tilting frame with props on can
  strike the restraint or ground. Restraint must allow tilt without prop contact.
- **Battery sag** to the 10.2 V critical threshold triggers Land; at 4.10 V start
  and a 3-second test this should not occur, but watch it.

## Procedure (brief, low)

1. Charge to full (charger DONE) and check balance. Re-verify pre-conditions 1–9 above.
2. Props **off**: run the four-corner test; confirm 1->FR, 2->RL, 3->FL, 4->RR and
   correct spin. Props **on**: confirm CW/CCW and curved-up.
3. Aircraft **free to tilt** (NOT clamped -- see the 2026-12-24 correction above).
   Open the modern GCS; tick nothing (SIM off). Confirm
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
| M4 drops to idle, frame rolls left | the front-left ESC is confirmed bad under load | swap that arm's ESC for a spare (they are four separate units, not a 4-in-1)        |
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
