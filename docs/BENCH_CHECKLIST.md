# Bench hover test — one-page checklist

Companion to `HOVER_TEST_PLAN.md`. This is the sheet to have in hand; the plan
is the reasoning. Values below are read from
`params/arducopter_3.6.12_pre_flash_usb.parm` — they are the aircraft's own, not
defaults.

**Read this first:** the aircraft must be **free to tilt**. `HOVER_TEST_PLAN.md`
still says "restrained" in its step 3, which contradicts its own 2026-12-24
correction: _a rigidly clamped vehicle tipped on every one of six attempts, and
none of the flips happened in a configuration that could have hovered._ Free,
level ground, clear space, 1–2 seconds.

---

## 1. Set — before any prop turns

### The three parameters that decide your safety envelope

| Parameter       | Your value | What it means here                                                           |
| --------------- | ---------- | ---------------------------------------------------------------------------- |
| `FS_THR_ENABLE` | `1`        | Failsafe is **on**.                                                          |
| `FS_THR_VALUE`  | `975`      | Fires only **below 975 µs**. A **frozen** stick above 975 does **not** fire. |
| `BATT_LOW_VOLT` | `10.5` V   | At 3.5 V/cell. Act: `BATT_FS_LOW_ACT 2` = RTL.                               |
| `BATT_CRT_VOLT` | `10.0` V   | Act: `BATT_FS_CRT_ACT 1` = Land.                                             |

> **The one setting to change for this test:** set `FS_THR_ENABLE 0` **only if
> you accept that a frozen link keeps the last throttle, with no automatic
> cut.** Your receiver froze before (`c#26`). The safer choice is to **leave
> `FS_THR_ENABLE 1`** and rely on your hand on the throttle plus a second person
> on the battery. Do not change this to "make the test start".

### Charging and pre-arm

- Pack **fully charged**, charger reporting **DONE**. Read the balance lead if
  unsure — all three cells within ~10 mV of each other and stable is the test,
  **not a voltage target**.

  **Corrected 2026-12-29:** an earlier version of this sheet demanded
  ">= 12.3 V (4.10 V/cell)". That was wrong for this aircraft. **The operator's
  3S 5200 pack reads 11.9 V when fully charged** (3.97 V/cell), and the repo's
  own record already shows 11.796 V after charging on 2026-12-22. A 3S pack is
  not obliged to reach 4.20 V/cell, and treating 12.3 V as the gate wrongly
  reported a full pack as uncharged — repeatedly, and it blocked the test each
  time.

  **The gate is "full and balanced", not a voltage number.** Use the charger's
  own "full" indication and the balance lead.
- `ARMING_CHECK 1` — all checks on. Do not disable it to get airborne.
- `ANGLE_MAX 4500` (45°) — this is your tilt limit and your abort reference.
- `COMPASS_USE 1`, `AHRS_EKF_TYPE 2`, `EK3_ENABLE 0` — as flown.

### Physical

1. Props **off**: four-corner test, `DO_MOTOR_TEST` seq 1–4. Confirm
   **1→FR, 2→RL, 3→FL, 4→RR** and correct spin direction.
2. Props **on**: CW/CCW per corner, **curved side up**, nuts firm, retainers on.
3. Free, level, clear ground. Nothing within **2 m**. Nothing above.
4. Transmitter in hand. Second person at the battery.

---

## 2. Watch — during the hold, and in the log after

### On the GCS, live

| Item                             | Success looks like                                   |
| -------------------------------- | ---------------------------------------------------- |
| **M4 (front-left) bar vs M1–M3** | M4 tracks the others                                 |
| Attitude (ADI)                   | stays within a few degrees; **never** approaches 45° |
| Battery voltage                  | stays above **11.0 V**                               |

### In the log afterwards — the four records that matter

| Log record | Field           | What to read                                         |
| ---------- | --------------- | ---------------------------------------------------- |
| `RCOU`     | `C1..C4`        | per-motor output during the hold                     |
| `ATT`      | `Roll`, `Pitch` | max absolute value over the hold                     |
| `VIBE`     | `VibeX/Y/Z`     | your aircraft ran 1.2–1.5 at rest; watch for a climb |
| `MSG`      | text            | **`EKF… in-flight yaw alignment complete`** — see §4 |

### The compass lead: tested on the aircraft 2026-12-29 — eliminated

In the simulator, `EKF2 IMU0 MAG0 in-flight yaw alignment complete` fired as
thrust came on, which raised the hypothesis that a yaw re-solve at spin-up is a
tilt command.

**Tested on the aircraft, props off, spooled to 1600 us for 20 s: zero
`yaw alignment` messages.** The compass was healthy throughout
(`CMP:n=2 mG 572-589`, `CMP0 h=1 mG=591`, `CMP1 h=1 mG=627`). The hypothesis is
withdrawn. **The compass is not the fault.**

### What props-off testing cannot tell you

With props off there is no load, so the outputs only show what the controller
commands, not what the ESCs deliver under current.

**Measured twice, with different results, and the difference matters:**

| Run | Transmitter | Mean spread C1-C4 | Reading |
| --- | --- | --- | --- |
| earlier | **OFF** (`rssi 0`) | **334 us** | contaminated by a failsafe state |
| 2026-12-29 | live | **40 us** | genuine command symmetry |

With a live transmitter the four outputs were **1223 / 1262 / 1262 / 1223** —
each diagonal pair identical to the microsecond. **Do not quote the 334 us
figure**; it was a measurement of a failsafe, not of the ESCs.

**The useful conclusion: at no load all four channels command equal thrust and
no channel is weak.** That does not extend to load. Three props-off tests now
agree, so if a fault exists it is load-dependent and only the props-on test can
reach it.

### The frame's resting pitch is a precondition

Measured 2026-12-29: roll settles to 0.24 deg but **pitch sits at 3.2 deg**.
Level the frame on a spirit level before the props-on test. A test started from
a 3 deg offset begins with the controller correcting a tilt nobody caused.

---

## 2b. Arming is the operator's action, never a script's

Measured 2026-12-31: two test scripts armed the aircraft and failed to disarm it.
One had no disarm call; the other was killed by an execution timeout before its
`finally` block could run. Both ended with **`base_mode 209` and motors at idle**,
recovered only by a forced disarm.

**Therefore:** the person holding the transmitter arms and disarms. A script may
read, log and cut throttle, but it must not be the only thing that can disarm.

**If a script does arm**, it must finish well inside its own timeout, and the
operator must watch `base_mode` throughout.

## 2c. Do not send `rc_channels_override` while testing the RC link

Measured 2026-12-31: seven apparent "receiver link drops" over one session turned
out to be caused by the test harness itself. Every `rc_channels_override` sent to
the aircraft competes with the real receiver stream; the frames pause, the
frame-timeout failsafe fires, and `PreArm: Radio failsafe on` appears.

**A 90-second monitor with no override sent gave 122 samples, `chancount` 14
throughout, zero drops.** The receiver was never at fault.

**Rule:** if you are testing whether the RC link is stable, send nothing but
reads. Overrides belong to motor tests, not to link tests -- and they must be
paired with a disarm in a `finally` block.

**`rssi 0` is also not a fault.** `RSSI_TYPE 0` (Disabled) means the Pixhawk does
not read RSSI at all; the failsafe runs from the frame timeout and does not use it.

## 3. Abort — the numbers

**Cut throttle to zero, then disarm.** In this order:

| #   | Condition            | Threshold                                                      |
| --- | -------------------- | -------------------------------------------------------------- |
| 0   | **Starting pitch**   | more than **2°** from level before arming — fix the surface first |
| 0b  | **Battery low/critical** | leave `BATT_LOW_VOLT 10.5` / `BATT_CRT_VOLT 10.0` as they are — lowering them to start a test is forbidden |
| 1   | **Attitude**         | roll **or** pitch exceeds **15°** (a third of your 45° limit)  |
| 2   | **M4 vs the rest**   | M4 at idle (~1120 µs) while M1–M3 are above 1400               |
| 3   | **Divergence**       | any roll rate sustained above ~100 °/s                         |
| 4   | **Battery**          | below **10.8 V**                                               |
| 5   | **Stick response**   | any hesitation — disarm first, pull the battery if it persists |
| 6   | **Any doubt at all** | cut throttle. Ask questions with the props stopped.            |

**The single number, if you want one:** **15° of roll.** At that value the
vehicle has already left the envelope where the correction it is applying can
recover it, and your six recorded flips were past that point before the first
log sample with high motor output. Fifteen degrees is early, unambiguous, and
recoverable by cutting throttle.

---

## 4. What each outcome means

| Outcome                                               | Conclusion                                     | Next                                                                     |
| ----------------------------------------------------- | ---------------------------------------------- | ------------------------------------------------------------------------ |
| M4 tracks M1–M3, lifts level | parameters and motors sound | longer _brief_ hover in clear ground; the radio is the remaining blocker |
| M4 drops to idle, frame rolls left | front-left power path confirmed bad under load | diagnose that channel under load before replacing anything |
| Anything else                                         | log it                                         | diagnose from the log before any repeat                                  |

---

## 5. After, regardless

- Record the per-motor numbers in `NOTES/OPEN_WORK.md` with the date.
- Do not repeat on the same day to "see if it was a fluke". One controlled run,
  read the log, decide.
- If it flew level, the remaining blocker is the **radio** (frozen frame). A
  level hover does not close that.
