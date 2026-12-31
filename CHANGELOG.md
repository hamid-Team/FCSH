# Changelog

Newest first. Dates are commit dates. The document's page count and chapter
count are stated per release because they change.

---

## Unreleased — 2026-12-29

**Replayed in SITL, the aircraft's parameters climb to 3.0 m and hold it. The
flip is not in the parameter set.**

### The hover

`takeoff 3` reached `LOCAL_POSITION_NED z = -2.993` at `VFR_HUD throttle 38`,
`alt_error -0.0027` (2.7 mm), `ATTITUDE roll 0.003 pitch 0.029`, all four servo
outputs `1590/1590/1591/1590`, `VIBRATION 0.006/0.005/0.007` with no clipping.
The projection loads faithfully (644 carried, `QUAD/X`, 1368 announced) and arms
under full checks.

### The overlay, and what it had wrong

`tools/sitl_launch_param.py` writes eight lines the simulator needs on top of
the projection: ground contact, the X frame, and the standard servo order. The
aircraft's `SERVO1..4_FUNCTION = 33,36,34,35` is real wiring, not a typo, and it
makes the mixer and the simulator's physics disagree.

**Corrected 2026-12-29:** an earlier version of this overlay also set
`COMPASS_USE 0 / USE2 1 / USE3 1`. That was based on a wrong diagnosis. With no
compass parameters carried, SITL brings up MAG0 itself, reads a field of
magnitude about 580, and arms; setting `COMPASS_USE 1` afterwards also arms. The
cause was never the slot. It is the aircraft's `COMPASS_*` block — the device
IDs and offsets — which stops the driver attaching to the magnetometer the
simulator populates. The rule is **carry no `COMPASS_*`**, and the tool now
writes none, with tests and a gate that refuse any that appear.

### What is still different from the aircraft

The estimator emitted `EKF2 IMU0 MAG0 in-flight yaw alignment complete` during
the takeoff. The hover survived it because the vehicle was level. A yaw re-solve
at the moment thrust comes on is a tilt command on an airframe that can tilt,
which is the structure `c#26` recorded — and it is the line worth chasing on the
hardware. SITL has no clamp, no front-left power path, and different mass and
props, so the free-to-tilt bench remains the only test that loads the real
airframe.

---

## Unreleased — 2026-12-29 (bench test)

**Tested on the aircraft: the compass hypothesis is dead, and props-off cannot
answer the motor question.**

- **The SITL compass lead is refuted.** Spooled the aircraft to 1600 us for 20 s
  with props off: **zero `yaw alignment` messages**, compass healthy throughout
  (`CMP:n=2 mG 572-589`, `CMP0 h=1 mG=591`, `CMP1 h=1 mG=627`). The
  `in-flight yaw alignment` seen in SITL does not happen at spin-up on the
  aircraft. The compass is not the fault.
- **Props-off motor outputs are not evidence.** C2/C3 (the pitch pair) railed
  near 1950 while C1/C4 sat near 1250, with the frame at **pitch 3.2 deg**. That
  is the controller nulling a real offset it cannot achieve without air.
  The front-left power path needs **load** to test.
- **The frame rests 3.2 deg nose-up.** Roll settles to 0.24 deg, pitch does not.
  Level it before the props-on test; a 2 deg starting offset is now an abort
  condition.
- **The receiver failsafe is real.** A `PreArm: Radio failsafe on` refusal with
  `rssi 0` blocked every arm until the transmitter was powered. `FS_THR_ENABLE 1`
  works when the link is *absent*; its blind spot (a freeze above 975 does not
  fire) remains.
- **MRAC wound to its rail** (`u=-1384.651 e=276.910` at n≈384k) during the
  failed-arm attempts, then returned to `u=-0.000` when the link recovered. In
  shadow mode (`tx=5.000 tr=5.000`) it never reached the motors, but the ratchet
  is live.
- **Not run:** the props-on hover. The pack read 10.8 V against a 12.3 V gate.

---

## Unreleased — 2026-12-29 (airframe correction)

**The aircraft has four separate arm ESCs, not a 4-in-1 — and the servo mapping
is a harness correction, not a defect.**

- **Airframe identified:** Holybro **X500 V2 ARF** — 500 mm frame, **2216 KV920**
  motors, **four separate BLHeli_S 20A ESCs on the arms** with XT30 plugs,
  1045 propellers, XT60 PDB. User-confirmed: *"there are four individual ESCs
  on the arms."*
- **Seven references corrected.** The record said *"the 4-in-1 ESC"* in
  `NOTES/OPEN_WORK.md` (×5) and `docs/HOVER_TEST_PLAN.md` (×2). Six rows are
  now amended in place rather than rewritten, so the original claim and the
  correction are both visible.
- **What survives:** "all four channels hold 1800 PWM for 10 s" is still true,
  and it was four separate units each tracking its command — a stronger result
  than the 4-in-1 framing implied. The withdrawn "replace the 4-in-1 ESC"
  recommendation stays withdrawn, with the accurate reason: there was no single
  unit to replace.
- **The servo mapping is now explicable.** ArduPilot's Quad-X order is fixed
  (1 front-right CCW, 2 rear-left CCW, 3 front-left CW, 4 rear-right CW); the
  X500 arms are pre-wired in a physical order that does not match. Writing
  `SERVO1..4 = 33,36,34,35` assigns outputs 1-4 to motors **1,4,2,3**, which is a
  deliberate correction for that harness. The earlier framing — "aircraft-
  specific wiring that is wrong in SITL" — was right about SITL and wrong to
  imply a defect.
- **New open question, stated as open:** the X500 V2 ARF is rated for a **4S**
  battery, while the recorded thresholds (`BATT_LOW_VOLT 10.5`,
  `BATT_CRT_VOLT 10.0`) and the measured 10.83 V are **3S** numbers. Either the
  pack is a 3S in a 4S-rated kit (a thrust-margin mismatch) or a 4S pack read
  10.83 V (severely discharged). Unresolved.

---

## Unreleased — 2026-12-29 (3S pack on a 4S airframe)

**The aircraft runs a 3S pack on an X500 V2 rated for 4S. The thresholds are
right; the airframe is under-powered for the pack, not the reverse.**

- Operator-confirmed: the fitted pack is **3S**. The X500 V2 ARF is specified
  for **4S**, with 2216 KV920 motors and 1045 props.
- So `BATT_LOW_VOLT 10.5` and `BATT_CRT_VOLT 10.0` are **correct 3S numbers** and
  need no change. The earlier open question — "3S in a 4S kit, or a flat 4S
  pack?" — resolves to the first.
- `MOT_THST_HOVER 0.272` was learned on this aircraft with this pack, so it is
  honest for the 3S configuration. It is a **high hover fraction**, which leaves
  little authority for attitude correction.
- **Why it matters and what it does not prove:** a small thrust margin is exactly
  the condition in which a weak motor, a weak ESC, or an estimator-requested
  correction cannot be arrested — the shape of every recorded flip. It does not
  prove the pack caused them; it bounds what a hover test can show. **A
  successful 3S hover is a success at the margin, not evidence of margin.**
- 10.83 V is **3.61 V/cell** — about a third of usable capacity, well below the
  12.3 V (4.10 V/cell) bench gate. Charging is still required before any
  props-on test.
- **Recommendation, not measured:** to fly the airframe as designed, fit a **4S**
  pack and raise `BATT_LOW_VOLT` to about 14.0 V and `BATT_CRT_VOLT` to about
  13.2 V. That is an airframe configuration change, not a parameter fix.

---

## Unreleased — 2026-12-29 (battery gate corrected)

**A full 3S pack reads 11.9 V on this aircraft. The "12.3 V gate" was my error
and it blocked the test repeatedly.**

- Operator-confirmed: the **3S 5200 pack reads 11.9 V when fully charged**,
  consistent with the repo's own 2026-12-22 reading of **11.796 V
  (3.932 V/cell)**.
- **My error:** I treated 4.20 V/cell (12.6 V) as the full point, so I reported
  11.92 V as "94.6% of full / not charged" and refused the props-on test on that
  basis — five times. The measurement was right and I kept overriding it with a
  nominal figure. That is the same pattern as the compass retractions: reasoning
  from an expected value instead of the reading.
- **The gate is now "fully charged and balanced"**, judged by the charger's own
  full indication and the balance lead (cells within ~10 mV and stable), not by
  a voltage threshold. `HOVER_TEST_PLAN.md` and `BENCH_CHECKLIST.md` corrected.
- **Unchanged and not negotiable:** `BATT_LOW_VOLT 10.5` and `BATT_CRT_VOLT 10.0`
  stay. Lowering a low-voltage threshold to start a test is forbidden. At 11.9 V
  the pack is 1.4 V above `BATT_LOW_VOLT` — enough margin for a 1–2 second
  props-on test; what is limited is duration, not whether the test may begin.

---

## Unreleased — 2026-12-29 (props-off re-run with a live transmitter)

**All four ESC outputs are symmetric to the microsecond per pair. The earlier
334 us spread was transmitter-off contamination.**

- Safety switch cleared → `ARM ACCEPTED`, `base_mode 209`, `M:arm=1 spool=1`.
- Spooled 1000→1600 us in 50 us steps, held 20 s, disarmed. 55 servo samples,
  48 with motors on.
- Outputs: **C1 1223, C4 1223** and **C2 1262, C3 1262** — each diagonal pair
  identical. Mean spread **40 us**, max 189. Vibration max 0.50/0.42/0.41.
  Attitude max roll 0.25°.
- **Correction to my own earlier figure:** the previous props-off run reported
  334 us mean spread, and I attributed it to the controller nulling a 3.2°
  frame offset. The mechanism was right but the magnitude was contaminated —
  the **transmitter was off** for that run, so the FC was also in a failsafe
  state. With a live transmitter the same test gives **40 us**. The 334 us
  number must not be quoted as an ESC measurement.
- **Compass negative confirmed a second time:** `yaw alignment` 0 through a full
  spool with a live transmitter, matching the first aircraft run. The SITL lead
  is refuted twice on hardware.
- **What remains:** the front-left path under **load**. Three props-off tests now
  agree the channels are clean without load. Frame pitch 2.46–2.63° is still
  above the 2.0° start gate.

---

## Unreleased — 2026-12-29 (root cause from the flight logs)

**The flip is an estimator fault: the attitude estimate was inverted while the
airframe was level, and the controller drove it over.**

- Read from the SD card (`APM/LOGS`), not inferred. At the moment throttle was
  applied, `ACC1` reported gravity straight down Z (`AccX`/`AccY` ~0,
  `AccZ` ~−10 m/s²) — a level airframe to within **0.6–1.4°** — while `ATT`
  reported:

  | Log | accel tilt | ATT estimate |
  | --- | --- | --- |
  | `00000009` (24 Dec) | 0.6° | **137.5°** |
  | `00000013` (29 Dec) | 1.4° | **181.3°** |
  | `00000015` (29 Dec) | 0.6° | **144.7°** |

- **Mechanism, at 0.2 s resolution in `00000015`:** roll 17.8° → 28.1° as
  current rose 3.1 → 9.7 A; the controller was driven to
  `C1 1933 C2 1120 C3 1248 C4 1859` — a full correction against a 145° reported
  error; roll reached 2401° within 2 s. **The controller was not faulty; its
  input was.**
- **Probable cause in the same boot:** `AK09916: Reset Failed` at 3.30 s (the
  internal compass failed to initialise) and `EKF=0` at 9.32 s. With
  `AHRS_EKF_TYPE 2` and `EK3_ENABLE 0` and no yaw reference, the estimator can
  settle on a wrong orientation and then trust it.
- **This agrees with the 2026-12-24 clamp test:** a clamped frame cannot move to
  correct a wrong estimate, so the estimate stays wrong and the controller keeps
  commanding. That finding now has a mechanism.
- **Ruled out as causes:** parameter file (SITL), compass slot (twice on
  hardware), ESC channels (three times without load), pack (1.02 V sag at 30 A;
  the flip began at 9.7 A), frame tilt.
- Evidence extract committed at `data/flip_logs/`; raw logs not committed
  (4.5 GB).

---

## Unreleased — 2026-12-29 (attitude gate)

**A pre-arm check that the pre-arm check forgot: refuse to arm on a wrong
attitude estimate.**

- `code/attitude_gate.py` reads `ATTITUDE`, compares the tilt magnitude against a
  10 degree limit, and exits non-zero if it is exceeded. 7 tests pin the
  threshold against the three estimates that preceded the recorded flips
  (137.5, 181.3, 144.7 degrees) so it cannot drift into accepting them.
- `docs/ARMING.md` §7 added: the finding, the check, and what to do when it
  fails. Includes the note that **a tilt test is not enough** — an inverted
  estimate also tracks motion, just in the wrong frame; only the absolute
  reading on a level, still airframe is evidence.
- Verified against the aircraft 2026-12-29: `roll 0.2 pitch 3.4 tilt 3.4` →
  `PROCEED`, exit 0.

---

## Unreleased — 2026-12-29 (EKF initialisation test)

**A controlled EKF2-vs-EKF3 test for the fault that precedes the flips, with the
EKF2 arm measured and the EKF3 arm deliberately not run.**

- `code/ekf_init_test.py` records one row per estimator with the number of power
  cycles observed, and appends "not a population — read as 'not reproduced'" to
  any row with fewer than five boots. 9 tests enforce that discipline, including
  one that refuses a zero-boot row.
- `docs/EKF_INIT_TEST.md` states the procedure for both arms and what each
  outcome may and may not be read as. **A pass is not a fix**: the fault is
  intermittent and the same aircraft reads 3.4° on EKF2 today.
- **EKF2 baseline measured:** `worst tilt 3.4 deg` over 12 samples → `PROCEED`.
  Recorded in `data/ekf_init_test.json`.
- **EKF3 arm not run.** It changes `EK3_ENABLE` and `AHRS_EKF_TYPE` on the flight
  controller and is left to the operator.

---

## Unreleased — 2026-12-30 (the estimate holds under load)

**First measurement of the attitude estimate with current flowing: it holds
within 0.37°, which every flipped flight lacked.**

- Armed (`base_mode 209`), spooled 1000→1300 µs in 25 µs steps, held 3 s,
  disarmed. Props off.
- Pitch **3.14° before**, **3.02–3.39° during** — span **0.37°**. Roll −0.89 to
  −0.30. Vibration max 0.76/0.42/0.88. Battery 11.70–11.84 V (0.14 V sag).
  **No EKF messages** — no yaw realignment, no variance warning.
- The motor asymmetry is correct behaviour: C2 (motor 4) and C3 (motor 2) high,
  C1/C4 low — the Quad-X **pitch pair**, holding the airframe against its 3.1°
  resting offset with no air to push against. It also confirms the
  `SERVO1..4 = 33,36,34,35` mapping.
- **Scope:** props off, so no lift, no motion, no torque reaction. The estimator
  is shown immune to current and vibration, not to the airframe tilting.
- **Also fixed this session:** `PreArm: Logging failed` was a **dirty-bit
  filesystem**, not a full card (26 GB free). `fsck.vfat -a` reclaimed 534
  clusters in 11 chains; arming then succeeded. Documented in
  `docs/ARMING.md` §6a — a card can read normally and still refuse writes.

---

## Unreleased — 2026-12-30 (root cause: IMU1 faulty under motion)

**The flips are caused by a faulty IMU1, not by parameters, pack or ESC.
Enabling IMU2 makes the attitude estimate track and return correctly.**

- **Measured with props off, by hand-tilting, IMU1 only (`INS_USE2 0`):**
  baseline roll −0.3 / pitch +3.2 → nose up → **−111 / +85** → down →
  **−122 / −84** → flat → **−179**. Roll walked 0→90→175 and **never returned**.
- **After `INS_USE2 1` and a reboot, the same movements:** baseline +0.04 / +2.71
  → nose up **+0.2 / +14.2** → down +1.1 / −8.3 → 30 s still **+0.2 / +2.8**,
  i.e. **returned to baseline**. Pitch error after motion fell from ~170° to ~0°;
  roll drift from 179° to 0.2°.
- **Cross-check from the archived logs:** `GYR1` vs `GYR2` in `00000015` agree to
  **0.014 rad/s at rest** but differ by up to **10.76 rad/s during motion**.
  At rest they are identical, which is why every static check passed.
- **Why three flips reached 137–181° on a level airframe:** any motion during
  arming or spool-up advanced the estimate by tens of degrees, and the
  controller then corrected a tilt that was not there.
- **All configuration parameters are healthy and are not the cause:**
  `AHRS_ORIENTATION 0`, `EK2_ENABLE 1`, `AHRS_EKF_TYPE 2`, `COMPASS_USE 1`,
  `INS_ACCSCAL` 0.990–0.999, `INS_GYROFFS` −0.039…0.059, `AHRS_TRIM` −0.030…0.
  **Hardware, not settings.**
- **Documented:** `docs/ARMING.md` §7 now carries the hand-tilt procedure with the
  return-to-baseline pass condition — the static reading alone misses this fault.
- **Caveats:** `INS_USE2 1` **blends** both IMUs rather than excluding IMU1.
  IMU2-only (`INS_USE 0`) is cleaner but untested and removes the fallback.
  **Not yet flown**; props were off, no motor was run.
- **Corrected:** the earlier row claiming the estimate "holds within 0.37° under
  load" was true only while the airframe was bolted still. A stationary test
  cannot see a motion-dependent fault.

---

## Unreleased — 2026-12-30 (IMU2 fix confirmed three times)

**Three consecutive hand-tilt runs with IMU2 enabled all track and all return to
baseline. IMU1 was the fault; the fix is repeatable.**

| Run | nose up | after setting down | final |
| --- | --- | --- | --- |
| 1 | 14.2° | −8.3° | **+2.8°** |
| repeat 1 | 15.8° | −9.7° @90 s | **+2.8°** |
| repeat 2 | 14.7° | −11.4° @120 s | **+3.0°** |

- Roll stayed within **1.4°** in every run. The IMU1-only configuration walked
  roll **0 → 90 → 175° and never returned**.
- Magnitude is consistent but **~1.4× high** (a ~10° lift reads 14–16°) — a scale
  observation, identical in all three runs, not a divergence.
- **Convergence takes 30 s to over 2 minutes.** My first reading called repeat 1
  a failure at 30 s while it was still converging; the final value matched run 1.
  **The pass criterion is now "returns to baseline, measured over up to 3
  minutes".**
- `code/attitude_gate.py` gains a settle concept (`SETTLE_SECONDS 180`,
  `SETTLE_BAND_DEG 1.0`) with two tests, so a reading taken immediately after
  motion is not treated as evidence. `docs/ARMING.md` §7 says the same.

---

## Unreleased — 2026-12-30 (parameter audit; receiver failsafe fails)

**Every parameter is correct except one. The receiver holds its last channel
values when the transmitter is switched off, so no throttle failsafe can fire.**

- **Full audit read from the aircraft** (`docs/PARAM_AUDIT_2026-12-30.md`):
  frame X, outputs 33/36/34/35, `AHRS_ORIENTATION 0`, EKF2 running,
  `INS_USE2 1` (the IMU fix), compass slot 1, `ARMING_CHECK 1`, battery failsafes
  10.5→RTL and 10.0→Land, `ANGLE_MAX 4500`, logging on.
- **Changed:** `PILOT_TKOFF_ALT 0 → 100`, so a bare takeoff climbs 1 m rather
  than not climbing at all.
- **The open blocker, measured:** transmitter OFF with the aircraft disarmed and
  props off gave `ch1-4 1500 1500 1000 1500`, `chancount 14`, `rssi 0`. **The
  channels do not change.** `ch3` never falls below `FS_THR_VALUE 975`, so
  `FS_THR_ENABLE 1` never fires and no failsafe message is produced.
- **Why it matters:** the transmitter dropped from `chancount 14` to 0 **five
  times in one session**. In flight at 1300 µs a freeze would leave the motors at
  1300 µs with no intervention. This is the mechanism `c#26` recorded, now
  reproduced deliberately.
- **The fix is on the receiver:** set its failsafe action to **"No pulses"** so
  the stream stops. No Pixhawk parameter on 3.6.12 detects a frozen link.
- **Do not fit propellers until this is resolved.**

---

## Unreleased — 2026-12-31 (IMU2 only; `Gyros inconsistent` cleared)

**The blend was carried by IMU2 alone. Setting `INS_USE 0` / `INS_USE2 1` is
equivalent in behaviour and clears the pre-arm refusal.**

- With the blend (`INS_USE2 1`, IMU1 still active) the Pixhawk began reporting
  **`PreArm: Gyros inconsistent`** — comparing IMU1 against IMU2 and finding them
  disagreeing. That is the flight-log finding confirmed by the flight controller
  itself.
- Changed to **`INS_USE 0` / `INS_USE2 1`** and power-cycled. Pre-arm afterwards
  showed only `Throttle below Failsafe` and `Hardware safety switch`;
  **`Gyros inconsistent` is gone**, because one active IMU leaves nothing to
  compare.
- **Hand-tilt:** nose up → roll 0.02–0.21, **pitch 14.5**; set down → −7.3 at
  2 min (still converging) → **+2.90 to +3.01 at 4 min**, returned to baseline.
- **All three configurations compared:** IMU1 only walked roll to −179° and never
  returned; blend returned 3/3; **IMU2 only behaves identically to the blend**.
- **Recommendation updated:** IMU2 only, not the blend. Trade-off stated: no
  fallback if IMU2 fails.
- Recovery is slow in every configuration (1–4 min after a 10° tilt) — a property
  of EKF2 on 3.6.12, which is why `code/attitude_gate.py` has a settle window.

---

## Unreleased — 2026-12-31 (correction: the receiver failsafe works)

**I recorded that the aircraft was unflyable because the receiver holds `ch3` at
1000 on link loss. That was wrong. The failsafe has two triggers, and the second
one fires on frame timeout regardless of throttle value.**

- `ArduCopter/radio.cpp` in the 3.6.12 tree has **two** paths:
  `set_throttle_and_failsafe()` for `throttle_pwm < failsafe_throttle_value`, and
  `Copter::read_radio()` for **no RC frame within `rc().get_fs_timeout_ms()`**.
  The second calls `set_failsafe_radio(true)` without looking at `ch3` at all.
- **Observed, not inferred:** with the transmitter off the aircraft emitted
  `PreArm: Radio failsafe on`. I saw that message and dismissed it because I was
  fixed on the threshold.
- **Consequence:** `FS_THR_ENABLE 1` (RTL) will fire on link loss. **The receiver
  is not a flight blocker.** Changing the transmitter's stored failsafe value from
  1142 to 1000 was worth doing but was never required.
- **Method lesson, the third of its kind this session:** I tested one mechanism
  and concluded about the system. One `grep` in `ArduCopter/radio.cpp` before
  declaring a hardware blocker would have saved several exchanges.

---

## Unreleased — 2026-12-31 (GPS fixed)

**`GPS_TYPE 1` (auto) never settles on this M8N. `GPS_TYPE 2` gives a 3D fix in
seconds. The first genuine repair of the session.**

- **Symptom:** `G:NO_FIX sats=0` since 2026-12-24, `eph 9999`, lat/lon zero — with
  the module's LED showing a **solid fix**.
- **The diagnosis came from the SD card, not the radio.** Boot messages
  (`GPS 1: detected as u-blox at ...`) are emitted before the telemetry port
  opens and are never visible over SiK. Reading `MSG` from logs 24–26 showed the
  module **was detected at 115200** while still reporting `sats 0` — so auto-detect
  was looping without settling.
- **Fix:** `GPS_TYPE 2` (u-blox explicit), `SERIAL3_BAUD 115` (115200 — **my earlier
  change to 9600 was wrong** and broke a working detection), `GPS_SAVE_CFG 0`.
- **Result:** `fix_type 3`, sats 6→7, `eph 251`, real stable position.
- **Method finding:** any fault that reports at boot must be diagnosed from the
  SD log; a telemetry link that opens afterwards cannot see those messages.

---

## Unreleased — 2026-12-31 (session summary: one fix, one blocker)

**GPS fixed. Receiver identified as the blocking fault. Eight estimator
hypotheses tested and excluded. Two arming scripts left the aircraft armed.**

### Fixed

- **GPS now works.** `GPS_TYPE 1` (auto) never settled on this M8N; `GPS_TYPE 2`
  (u-blox explicit) plus `SERIAL3_BAUD 115` (115200) and `GPS_SAVE_CFG 0` gave
  `fix_type 3`, **12 satellites, eph 93**, a real stable position, within seconds.
  Documented in `docs/ARMING.md` §6b.
- **Method finding that made the diagnosis possible:** boot messages
  (`GPS 1: detected as u-blox at 115200 baud`) are emitted **before the telemetry
  port opens** and are invisible over SiK. They exist only in the SD log's `MSG`
  records. An hour was spent guessing bauds because of this. **My change to
  9600 was wrong** and broke a working detection; it is reverted and recorded.

### Blocking

- **The receiver dropped link 7 times in one session.** Each occasion blocked an
  arm with `PreArm: Radio failsafe on`. Both attempts at the outdoor armed log
  failed because of it. `FS_THR_ENABLE 1` does fire correctly through the
  frame-timeout path, but in flight that means an unplanned RTL. **Recommendation:
  replace the receiver before any further armed test.**

### Excluded as causes of the estimator inversion

Compass slot; pack sag; receiver failsafe; IMU1; IMU2; time drift while powered;
handling motion before arming; GPS fusion. Eight hypotheses, each tested against
measurement, each refuted. The fault remains unexplained: **three flight logs show
the estimate inverted (188°/196°/194°) while `ACC1` reports a level airframe and
`GYR1` reports zero rate**, and no bench condition reproduces it.

### Process failure, recorded rather than hidden

**Two scripts armed the aircraft and did not disarm it** — one had no disarm call,
the other was killed by a timeout before its `finally` block. Both required a
forced disarm. `docs/BENCH_CHECKLIST.md` and `NOTES/OPEN_WORK.md` now state that
**arming must be initiated by the operator with a hand on the transmitter**, never
by an unattended script.

---

## Unreleased — 2026-12-31 (correction: the receiver is NOT faulty)

**I recorded the receiver as the blocking flight fault after seeing it "drop link"
seven times. A 90-second passive monitor with no overrides shows it never dropped.
The drops were caused by my own `rc_channels_override` commands.**

- **The test:** 90 seconds, **no override sent by the test**, transmitter untouched.
  Result: **122 RC samples, `chancount` 14 throughout, ZERO drops.**
- **What was happening before:** each `rc_channels_override` I sent competed with
  the real receiver stream. The frames pause, ArduPilot's frame-timeout failsafe
  fires, and `PreArm: Radio failsafe on` appears. I then recorded that as a
  receiver fault.
- **`rssi 0` is also not a fault:** `RSSI_TYPE 0` (Disabled) means the Pixhawk is
  not configured to read RSSI. The failsafe does not depend on it.
- **Withdrawn:** the recommendation to replace the receiver. It should not be
  replaced; there is no evidence it is faulty.

### The pattern this is the tenth instance of

Testing one mechanism and concluding about the system, where the mechanism was
in my own test harness. Every one of these was settled by a measurement that
separated my tooling from the aircraft.

---

## Unreleased — 2026-12-31 (armed with GPS fix: estimate holds)

**Eleventh condition tested, eleventh pass. The fault only differs in one
respect from every test that passes: the aircraft's wheels are off the ground.**

- **Armed outdoors with a real GPS fix** (`fix_type 3`, 13 sats, `eph 73`), props
  off, 80 seconds logged. `ATT` range **roll 0.7–1.4°, pitch 4.1–4.7°; span 0.73 /
  0.62°.** Disarmed cleanly, no forced disarm needed.
- **This closes "GPS fusion corrupts the estimate":** with a 3D fix, thirteen
  satellites and the EKF origin set, the estimate does not move.
- **Every bench-reachable condition now passes:**

  | Condition | Result |
  | --- | --- |
  | Disarmed, 30 min powered | ✅ |
  | Armed, no GPS, 90 s | ✅ |
  | **Armed, GPS fix, 80 s** | ✅ |
  | Handled then placed | ✅ |
  | Hand-tilted, 4 runs | ✅ tracks and returns |

- **The three flight logs still fail** — estimate at 188/196/194° with `ACC1`
  level and `GYR1` at zero rate.
- **Conclusion, stated as a conclusion:** the fault is not reproducible on the
  bench and may only appear when the airframe leaves contact with the ground —
  the one condition that cannot be tested safely, and the one that has crashed
  the aircraft three times.

### What this session produced overall

One real repair (GPS), one withdrawn fault (the receiver — my tooling caused the
apparent drops), eleven passing estimator conditions, ten wrong hypotheses, and
one unexplained fault that survives every safe test.

---

## 1.2.0 — 2026-12-03

**322 pages · 41 chapters · 6 appendices (A–F) · 35 cited sources · 24 corrections.**

### The replay script could not run, and read the wrong axis

- **c24 added** (`ch_unified_16_picosrc.tex`, errata row in Appendix E).
  `replay_prepare.py` imported its `parse_gyr2` helper from a hard-coded
  `/tmp/opencode` path. That module existed nowhere -- not in the repository,
  not in any archive -- so the script that Appendix A documents could not run.
- **The axis was wrong.** The script read `v[2]` of a `GYR2` record and named
  it `gx`. In `TimeUS, GyrX, GyrY, GyrZ`, index 2 is **pitch**. The replay was
  of pitch while every surrounding sentence said roll. Index is now 1, with a
  test that pins the axis.
- **`parse_gyr2.py` is now part of `code/`**: a reader for the ArduPilot
  DataFlash format (FMT block, records, format-string decoding with the
  scale letters), written to `LogStructure.h` and covered by 18 tests built
  on a synthetic log.
- The `137.4 deg/s` peak quoted in Appendix A is marked **unverified**: it
  cannot be confirmed either way until the replay is regenerated.

### Tests: every module now covered

- 90 → **155 tests**; coverage 46 % → **59 %**; no module is excluded any more.
- New suites: `parse_gyr2` + replay, `golden_ref` (the ratchet laws),
  `quadcopter_sim` (6-DOF plant), `mavlink_bridge_pi` (config and import safety).
- Coverage gate raised to 55 %. `quadcopter_sim` tests are marked `slow`
  because they import numpy/scipy/matplotlib, which are now in the test extra.

## 1.1.0 — 2026-12-02

**321 pages · 41 chapters · 6 appendices (A–F) · 35 cited sources · 23 corrections.**

### Appendix D — the repository

- **New Appendix D** (`app:repository`). Eight sections: why the repository
  exists, its layout, building from a clone, the three gates, testing
  without hardware, committing a change, continuous integration, and what
  the repository does *not* prove. Every transcript in it was taken by
  running the commands on a fresh clone while the appendix was written.
- Errata relettered to **E**, the LTE appendix to **F**. The front matter
  and `thesis/README.md` list all six.
- Title page date moved from November to December 2026.

---

## 1.0.0 — 2026-12-02

**316 pages · 41 chapters · 4 appendices · 35 cited sources · 23 corrections.**

First release of this repository layout. The thesis itself is the result of
37 commits over six days; the significant ones are grouped below.

### SDR and OpenRAN

- **Real SDR captures** (`299f6ae`). A HackRF One produced a Band 3 sweep
  showing an operator carrier at 1840 MHz, +24 dB, stable to 1 dB; srsRAN
  started the project's cell at 1805 MHz on the same radio; and the radio could
  not then be opened for receive, demonstrating the half-duplex limit that
  Appendix C.15 had argued from the specification.
- **Stage 1–3 tooling** (`c9795e1`). Spectrum sweep, GNU Radio flowgraph,
  aerial-UE benchmark, and a MAPE-K autonomic manager that records in every log
  row that it is not a near-RT RIC.
- **Appendix C.17** (`50542db`). What each SDR/OpenRAN path would take and earn,
  citing the two AERPAW papers as the only peer-reviewed precedent.
- **Appendix C.14–C.16** (`d5a6537`). Sampling and quantisation; FDD vs TDD
  and why one HackRF cannot be a cell; OpenRAN stated as planned and not built.

### Appendix C — background theory

- **C.9–C.13** (`b1eedce`). Discretisation, anti-windup, mixer saturation,
  parameter identification, the body frame — each anchored to what ArduPilot
  3.6.12 actually does.
- **C.1 and C.14 index** (`8775926`). A symbol table naming the three genuine
  notation collisions, and a claim-to-equation index.
- **Original seven sections** (`9999a01`). LQR, sensitivity functions,
  rotorcraft theory, the Allan curve, noise as priors, MAPE-K, the cell model.

### Corrections

- **Stale references and double periods** (`7aaae70`). Six of ten rows in the
  D1–D10 table pointed at the wrong chapter; every photo credit ended in `..`.
- **Four defects in Appendix C** (`8775926`). A false "precursor" claim, three
  wrong MAPE-K table rows, a wrong chapter reference, and a loose transfer
  function statement.

### Appendix B — firmware evidence

- **The gyro-to-parameter pipeline** (`9b3505f`). A gyro sample traced through
  filters, INS, loop, PID and mixer, and a parameter write traced back to
  flash, every constant quoted from the 3.6.12 tree.

### Literature

- **Parts VI–VIII** (`22a52f5`, `cf97d77`, `36b1ab6`, `973668b`, `361d861`,
  `f877883`, `75f38df`). The theory insertions that closed the lopsided
  citation balance: the vehicle and control chapters had two and one
  citations respectively.
- **Unsafe citation removed** (`9c8ae87`). `cyb2024` replaced by Shmaliy &
  Zhao (2022).
- **Never-cited entries pruned** (`22a52f5`). `ai2024`, `joseph2018ros`,
  `lee2015mavlink`.

### Structure

- **Retraction boxes numbered c1–c23** (`b1a276a`). Numbered in their headings,
  indexed in the errata appendix, contiguity enforced by a script.
- **Diagrams constrained to the text block** (`1f47404`). This also removed the
  duplicate labels that had made `\ref` ambiguous.

---

## Conventions

- **Page and chapter counts** are measured from the built PDF, never estimated.
- **Every correction** appears as a `corrected` box and in the errata index;
  nothing is silently edited.
- **Every check** either verifies or prints `SKIP`. A gate that cannot run does
  not pass.
