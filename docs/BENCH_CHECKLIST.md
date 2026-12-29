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

- Pack **≥ 12.3 V (4.10 V/cell)**, charger reporting **DONE**. Read the balance
  lead if unsure — 3.84 V/cell means still charging, not a ceiling.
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

### The specific thing SITL flagged

In the simulator, `EKF2 IMU0 MAG0 in-flight yaw alignment complete` fired as
thrust came on. It was harmless there because the vehicle was level. On your
aircraft a yaw re-solve at that moment is a **tilt command**.

**Search the log for `yaw alignment`. If it appears within a second of motors
spinning up, stop the programme and investigate the compass before any further
flight.** That is the one hypothesis this session added.

---

## 3. Abort — the numbers

**Cut throttle to zero, then disarm.** In this order:

| #   | Condition            | Threshold                                                      |
| --- | -------------------- | -------------------------------------------------------------- |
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
| M4 tracks M1–M3, lifts level, **no yaw re-alignment** | parameters and motors sound                    | longer _brief_ hover in clear ground; the radio remains the open blocker |
| M4 tracks, lifts level, **yaw re-aligns at spin-up**  | **compass/estimator** is the lead, not the ESC | log the compass behaviour, fix before more flight                        |
| M4 drops to idle, frame rolls left                    | front-left power path confirmed bad under load | replace the 4-in-1 ESC                                                   |
| Anything else                                         | log it                                         | diagnose from the log before any repeat                                  |

---

## 5. After, regardless

- Record the per-motor numbers in `NOTES/OPEN_WORK.md` with the date.
- Do not repeat on the same day to "see if it was a fluke". One controlled run,
  read the log, decide.
- If it flew level, the remaining blocker is the **radio** (frozen frame). A
  level hover does not close that.
