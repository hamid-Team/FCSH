# Flight Readiness Report — ArduCopter 3.6.12 / Pixhawk 2.4.8

Date: 2026-12-12
Aircraft: Pixhawk 2.4.8 quad-X, 3S 5200 mAh, FS-i6 / FS-iA6B (SUMD), TF-Luna.
Method: all values below were **read live over the SiK link** (815 parameters), not copied from memory.

---

## 1. Headline

The aircraft **arms, stays level, and every motor now produces thrust in the
correct direction**. It has **not yet lifted off**, and the records show why:
in every armed attempt the throttle never rose past ~17%, so the aircraft never
reached the throttle needed to fly.

There are three **open hardware defects** that still bar a normal flight:

| Defect                                          | Effect                  | Status                                        |
| ----------------------------------------------- | ----------------------- | --------------------------------------------- |
| Rear-right motor was wired backwards            | Negative thrust         | **FIXED** (two wires swapped; now blows down) |
| RC receiver intermittently holds a frozen frame | Sticks do nothing       | **OPEN** — recurring                          |
| Safety switch registers only sometimes          | Arm refused             | **OPEN** — needs replacement (~€7)            |
| No radio failsafe (`FS_THR_ENABLE=0`)           | Link loss = no reaction | **OPEN** — c29 hazard, brief flight only      |

---

## 2. What the last flight session showed (measured)

| Attempt              | Peak throttle | Max tilt | Left ground?                    |
| -------------------- | ------------- | -------- | ------------------------------- |
| Earlier (pre-fix)    | 9 %           | 0.8°     | no                              |
| Earlier (pre-fix)    | 8 %           | 0.8°     | no                              |
| After rear-right fix | 0 %           | 3.2°     | no (link frozen)                |
| Stick-verified       | 15 %          | 3.1°     | no                              |
| Latest               | **17 %**      | 9.7°     | no (dAlt −0.29 m, i.e. settled) |

**Reading of this table:** the aircraft is not failing to lift because of a
mechanical fault. The throttle channel simply never reached the ~35–40 % where
thrust exceeds weight. The 17 % peak is roughly the idle-to-low range, not flight
power. `MOT_THST_HOVER = 0.272` is the firmware's current hover estimate, which
is a _lower bound_, not proof of hover.

---

## 3. Parameters: true values vs expected

Legend: ✓ correct · ⚠ watch · �’ open defect / not a parameter fix.

### Frame and motor outputs — ✓ all correct

| Parameter       | Value | Correct? | Meaning               |
| --------------- | ----- | -------- | --------------------- |
| FRAME_CLASS     | 1     | ✓        | Quad                  |
| FRAME_TYPE      | 1     | ✓        | X (quad-X)            |
| SERVO1_FUNCTION | 33    | ✓        | Motor 1 → front-right |
| SERVO2_FUNCTION | 34    | ✓        | Motor 2 → rear-right  |
| SERVO3_FUNCTION | 35    | ✓        | Motor 3 → rear-left   |
| SERVO4_FUNCTION | 36    | ✓        | Motor 4 → front-left  |

Motor spin directions were **physically verified** at 60 % (test-order 1→FR CCW,
2→RR CW, 3→RL CCW, 4→FL CW), and every prop blows **down**. Both the mapping and
the thrust direction are correct.

### Motor / throttle — ⚠ one item to watch

| Parameter          | Value       | Correct? | Notes                                                                                                                   |
| ------------------ | ----------- | -------- | ----------------------------------------------------------------------------------------------------------------------- |
| MOT_SPIN_ARM       | 0.10        | ✓        | Idle when armed                                                                                                         |
| MOT_SPIN_MIN       | 0.12        | ✓        | Minimum spin                                                                                                            |
| **MOT_THST_HOVER** | **0.272**   | ⚠        | Lower than the 0.35 default. Update **after** the first real hover, from the logged throttle. Not the cause of no-lift. |
| MOT_THST_EXPO      | 0.65        | ✓        | Default                                                                                                                 |
| MOT_PWM_MIN / MAX  | 1000 / 2000 | ✓        | ESC range                                                                                                               |

### Radio calibration — ✓ correct

| Parameter      | Value                   | Correct?               |
| -------------- | ----------------------- | ---------------------- |
| RC1 (roll)     | 999 / 2000 / trim 1500  | ✓                      |
| RC2 (pitch)    | 1001 / 2000 / trim 1502 | ✓                      |
| RC3 (throttle) | 1002 / 1995 / trim 1002 | ✓ (trim at stick-down) |
| RC4 (yaw)      | 999 / 2000 / trim 1500  | ✓                      |

### Battery — ✓ correct, with a caution

| Parameter       | Value | Correct? | Notes                      |
| --------------- | ----- | -------- | -------------------------- |
| BATT_MONITOR    | 4     | ✓        | Analog V + I               |
| BATT_CAPACITY   | 5200  | ✓        | Matches the 5200 mAh pack  |
| BATT_VOLT_MULT  | 10.74 | ✓        | Metre-checked (c2x series) |
| BATT_LOW_VOLT   | 10.8  | ✓        | 3.6 V/cell                 |
| BATT_FS_LOW_ACT | 2     | ✓        | RTL                        |
| BATT_FS_CRT_ACT | 1     | ✓        | Land                       |

Caution: under load the pack already sagged to ~3.6 V/cell and latched
`PreArm: Battery failsafe on`. **Charge to full before flying.**

### Safety / failsafe — ✗ still open

| Parameter         | Value | Correct? | Notes                                                            |
| ----------------- | ----- | -------- | ---------------------------------------------------------------- |
| ARMING_CHECK      | 1     | ✓        | All checks on (c1 obeyed)                                        |
| **FS_THR_ENABLE** | **0** | ✗        | **No throttle failsafe.** c27/c29. Brief, low, held flight only. |
| FS_THR_VALUE      | 1050  | —        | Irrelevant while enable = 0                                      |
| COMPASS_USE2      | 0     | ✓        | 2nd compass off                                                  |

### Peripherals — ✓ correct

| Item             | Value                   | Correct?          |
| ---------------- | ----------------------- | ----------------- |
| RNGFND_TYPE      | 19 (TF-Luna) on SERIAL1 | ✓ reading ~0.08 m |
| SERIAL2_PROTOCOL | 2 (MAVLink, SiK)        | ✓                 |
| SERIAL4_PROTOCOL | 2 (Pico)                | ✓                 |

---

## 4. Live health at the time of this report

| Sensor      | Reading                 | Verdict      |
| ----------- | ----------------------- | ------------ |
| Attitude    | roll 0.01°, pitch 0.05° | level ✓      |
| EKF         | **EKF = 1**             | healthy ✓    |
| Battery     | 11.83 V, 99 %           | charged ✓    |
| Rangefinder | 0.08 m OK               | ✓            |
| Comm errors | 0                       | ✓            |
| IMU         | level reads ~0.0°       | calibrated ✓ |

---

## 5. What must be true before the aircraft flies normally

1. **Radio failsafe** — a receiver with a real failsafe bit (SBUS) and a working
   `FS_THR_ENABLE = 1`. Until then, only held, low, brief flights.
2. **Receiver that does not freeze** — the FS-iA6B holds a stale frame
   intermittently; the sticks must hold through a 30 s test on a full pack.
3. **Safety switch replacement** — arm must succeed with the LED in one defined
   state.
4. **Charged pack** — it must not sag below 3.6 V/cell while armed.
5. **A committed throttle input** — the sticks must reach ~35–40 %, not stop ~17 %.

---

## 6. Monitoring: how to watch all parameters

- **Parameter set:** captured to `/tmp/opencode/params.json` (815 values).
- **Live health:** the firmware's own panel text — `A:R=.. P=.. Y=.. EKF=..`,
  `B:..V ..A ..%`, `RNG:..m OK` — is the fastest all-in-one monitor.
- **Streams to request:** `ATTITUDE` (1), `SYS_STATUS` (2), `RC_CHANNELS` (6),
  `VFR_HUD`, `SERVO_OUTPUT_RAW` (10).
- **RC rule:** always judge the sticks over a **30 s** window; short windows lie.

To re-dump every parameter at any time:

    python3 tools/report_params.py     # (see below)

and compare with the table in §3.
