# Open work, stated rather than hidden

Every item here is a defect the author knows about. This file exists so that
none of them can be mistaken for an oversight.

## Document

| Item                                                      | Where           | Status                                                             |
| --------------------------------------------------------- | --------------- | ------------------------------------------------------------------ |
| `BATT_MONITOR = 0` on an aircraft that flew               | Ch 9            | **Open** — recorded, not fixed                                     |
| No battery low-voltage failsafe action                    | Ch 9            | **Open**                                                           |
| Failed internal compass (`COMPASS_USE`)                   | Ch 9, 11        | **Open** — diagnosed, not resolved                                 |
| Untracked `*.puml` sketches still show GP4/GP5 as ESC 3/4 | repository root | **Open** — not included in the build; the built diagram is correct |
| RC link reported as dropping (2026-12-08) | ARMING.md §6 | **Closed — not a link fault.** The "frozen" readings were stick pauses. A 90 s run measured 24.9 Hz, 39.3 ms median gap, 49.8 ms max, longest run of identical frames 0.4 s, and all four sticks arrive at full range when moved. The hardware test now distinguishes idle (skip) from a bit-identical held frame (fail). |
| Power module appeared to sense nothing (2026-12-08) | ARMING.md §4 | **Closed — not a fault.** 0 mV was measured before a reboot with the monitor newly set; after a reboot the same module reads 11.59 V, 0.07 A. The original entry called it a hardware fault and was wrong. Parameter writes need a reboot before being judged. |
| `FS_THR_ENABLE = 0` also disables failsafe recovery (2026-12-08) | ARMING.md §5 | **Recorded.** `radio.cpp:127` returns before the branch that clears `failsafe_radio`, so a latched flag cannot clear while the parameter is 0. Recovery: enable, hold throttle high, disable. |
| Two wrong readings of the switch indicator (2026-12-08) | ARMING.md §5 | **Corrected.** `base_mode` bit 128 tracks `motors->armed()`, not the switch (`GCS_Mavlink.cpp:70`), so every "safety_armed=False" probe measured a disarmed aircraft. And `BRD_SAFETYENABLE` is inverted: 0 disables the switch and force-arms at boot. Both are now in ARMING.md §5. |
| Safety switch board faulty -- arming ungated (2026-12-09) | ARMING.md §5 | **Open — hardware, needs a replacement part.** The switch board's LED tracks the button (flashing ↔ solid) and the Pixhawk's own LED goes green, but the arming gate never changes: it arms with the LED **blinking** and with it **solid**, in every run (five separate sessions). `BRD_SAFETYENABLE = 1`, `BRD_IO_ENABLE = 1`, `HAL_WITH_IO_MCU = 1` and `HAL_GPIO_PIN_SAFETY_IN` undefined, so the only path is the IOMCU register `flag_safety_off` (`AP_IOMCU.cpp:614`); the IOMCU link itself is healthy (`Vservo` 4817 mV from `iomcu.get_vservo()`, same PAGE_STATUS read). **The switch gates nothing and the aircraft must not fly.** Fix: replace the switch module (~EUR 5-8). Acceptance: refuses blinking / arms solid. |
| Motor mapping: stock values were correct all along | BENCH.md | **Closed 2026-12-09.** `SERVO1..4_FUNCTION = 33, 34, 35, 36` (stock). Verified by output measurement: test-order 1->front right, 2->rear right, 3->rear left, 4->front left, matching the X-frame once the angle convention is calibrated against the PLUS frame (`roll = cos(angle+90)`: negative = right; `pitch = cos(angle)`: positive = front). **Two session errors, both recorded:** settings were briefly changed to 33,35,36,34 and rewiring was advised twice, on a mis-conversion that called M2 rear-right and M4 front-left. Reverted; nothing was physically rewired. |
| Plant ID to be flown with two safety devices inert (2026-12-09) | Ch 9, c28 | **Decided, hazards recorded before the flight.** The safety switch arms in both LED positions and `FS_THR_ENABLE = 0`, so a lost link produces no reaction and no switch stops the motors. Flight is procedural mitigation only (low altitude, aircraft held, small roll input, operator on disarm). c28 written and in the errata index. **This does not make the aircraft flight-safe**; both devices are still to be repaired. |
| TF-Luna failure blamed on the Pico (2026-12-10) | BENCH.md | **Corrected — the blame was wrong.** With the Pico connected to SERIAL4 the TF-Luna read 0 cm / fixed 16 cm and reported LOW, and with the Pico unplugged it read 0.08–0.89 m and reported OK. That was written up as the Pico breaking the lidar. Re-tested later with the Pico connected and working: the lidar reported `RNG:0.13m OK` at the same time as the Pico published 616 NAMED_VALUE_FLOAT in 12 s. **Both work together on the same ports and settings.** The earlier reading was almost certainly the Pico being unpowered, or a connector disturbed by the plugging and unplugging done in between. The interference entry is withdrawn. |
| Receiver holds a stale frame when the transmitter pack sags (2026-12-10) | ARMING.md §6, c28 | **Open — recurring, three times in one day.** The RC link goes to a held frame: all channels at their rest values, receiver still emitting, transmitter display still showing sticks moving. A reboot cleared it twice; the third time it did not, with the FS-i6 pack at "middle bars". At the same time the SiK telemetry link fell to ~1.5 Hz, so the whole RF environment is marginal. The transmitter pack is the leading suspect and is being charged to full. **Plant ID must not be flown until the sticks hold through a long stability run on a full pack** — with `FS_THR_ENABLE = 0` a mid-flight freeze has no failsafe. |
| Pixhawk USB stopped enumerating (2026-12-10) | — | **Open — hardware.** Worked in the morning, then two firmware uploads died at "Uploading" and the port has not enumerated since, across reboots and a battery/USB-only power cycle. The FMU is **not** bricked: firmware is intact and the aircraft answers over the SiK radio (`sys=1`, heartbeat, panel output). `cdc_acm` is loaded and other USB devices on the same hub are fine, so this is the board's USB connector or cable, not the host. **Consequences:** firmware cannot be flashed (the 5 s-panel build is built but unflashed); logs are pulled from the SD card instead. Arming, motor test and plant ID all work over SiK. Try a different cable and a direct laptop port before anything else. |
| Battery deeply discharged while debugging (2026-12-10) | — | **Open — pack may be damaged.** Charged to 12.36 V, then fell to 7.79 → 7.40 V over hours of idle debugging with the pack connected: **2.47 V per cell**, below the 3.0 V/cell floor. Motor tests and arming were refused for this reason rather than attempted. Charge slowly (0.5 A) and check each cell; retire the pack if any cell will not recover above 3.0 V. Disconnect the pack when not testing. |
at calibration `BATT_VOLT_MULT = 16.76` gave **11.85 V reported against 11.85 V measured (0 % error)**; twenty minutes later, same pack at **11.82 V on the meter**, the aircraft reported a steady **18.39 V (+56 %)**, which is 6.1 V per cell and impossible for a 3S pack. A multiplier cannot produce a changing ratio, so the **ADC input itself is drifting**. Earlier swings of 6–13 V had been dismissed as load variation; that dismissal was wrong. **Note the trap:** the calibration was correct when made, so calibrating by the two-simultaneous-pairs rule is not sufficient on a drifting sensor — the proportional-error check must be repeated later, and a reading that later becomes impossible is the tell. Replace the power module; do not fly on this reading. |
**Consequence:** with `BATT_LOW_VOLT = 10.80 V` an inflated reading means the low-battery failsafe never fires; a swing the other way makes it fire uncommanded. **Do not fly on this reading.** 
**Procedure lesson, in ARMING.md §4:** two simultaneous pairs prove a calibration is right *then*; only a later check proves it stays right. A reading that later becomes physically impossible is the tell. |
**Why it blocks flight:** `BATT_LOW_VOLT = 10.80 V` is the 3S threshold. With the reading 45 % high the failsafe would fire at a real ~7.4 V — too late to save the pack — and a swing the other way would fire it uncommanded. |
| `BATT_CAPACITY` was set for the wrong pack | — | **Fixed 2026-12-10.** Was **1300 mAh**, the small HRB pack; the aircraft now flies the **5200 mAh 3S**. At 1300 the remaining-percentage would reach 0 % with the pack still about 75 % full, firing the low-battery failsafe far too early. Set to **5200**. `BATT_LOW_VOLT` stays 10.80 V (3.6 V/cell for 3S) and is correct for this pack. |
**What is not yet known:** whether the sensor is stable or merely correct right now. It was exact once today and 40 % off later, but that later error is now explained by the bad multiplier rather than by drift. **The test is a second meter/aircraft pair after 20 minutes**: if it still agrees, the calibration holds and the module is fine. If it diverges again, the module is faulty. |
| Power module wrongly blamed for a bad calibration | ARMING.md §4 | **Closed 2026-12-10 — the module is fine.** A 20-minute test settled it: aircraft **11.52 → 11.48 V** (−0.04 V, range 11.45–11.50) where earlier in the session it had swung **+6.4 V** (11.85 → 18.26). A correct sensor with a corrected multiplier moves by millivolts in twenty minutes, not by volts. **The fault was mine:** `BATT_VOLT_MULT` had been set to 16.76 against a reading taken while the pack was under different load, which is 60 % too high for this module; at 10.74 it reads 11.54 V against a meter at 11.59 V. 
**I told the author three times to buy a power module. That was wrong and is withdrawn.** The lesson, now in ARMING.md §4: a wrong multiplier makes a *correct* sensor display a wrong number, and because the error was calibrated under load it appeared to change with time -- which looked exactly like a failing divider. A repeated measurement at rest is what distinguishes the two. |
**Wrong method recorded:** `MAV_CMD_ACCELCAL_VEHICLE_POS` (42429) is implemented in ArduPlane, Rover and AntennaTracker but **not in ArduCopter 3.6**; sending it returns MAV_RESULT_FAILED and does nothing. Re-run on a charged pack. |
**Blockers cleared on the way:** accel calibration completed through Mission Planner's wizard (`INS_ACC_ID = 1246218`, and a tilt now reads **−74°** instead of 0° — the earlier calibration had been done with the aircraft flat and saved only a Z offset); gyro calibrated; `COMPASS_USE2 = 0` to clear 'Compasses inconsistent', which is harmless for a roll-rate fit. 
**Next:** run `identify_plant.py` on log 347 and judge by NRMSE, not by the numbers alone. |
| `identify_plant.py` read the wrong GYR2 column and fitted a counter | — | **Fixed 2026-12-11.** Three bugs, all of which produced plausible-looking output: (1) GYR2 columns were hard-coded to index 1, which is `SampleUS` on this firmware (`QQfff`), so the fit saw a microsecond counter and returned a > 1, tau = −104 s; (2) `RATE.R` was used raw although the log stores `degrees(rate_targets.x)` (`LogFile.cpp:1631`), a factor of 57; (3) `fit()` sampled the command on the gyro's time axis, indexing past the end of a list 100x shorter. Columns are now resolved by name, `RDes` is converted to rad/s, and the command is sampled on its own axis. The synthetic-log tests now use the real firmware formats, and the three known-plant recovery tests pass. |
| Hand-tilt plant ID cannot identify the plant at all | PLANT_ID.md §D, App C.12 | **Open — the method was wrong, not just imprecise.** Log 347, four roll steps by hand, motors idle. The command/gyro **correlation is +0.991** and spread is near-identical (0.119 vs 0.125 rad/s): the rate loop made the measured rate equal the command, so the plant sits *inside* the loop and is invisible from outside. Seven windows all fit well (NRMSE 1.6–4.4 %) and give **tau from −24857 ms to +953 ms** — nothing is identifiable. The 43 ms from the auto window is one arbitrary answer among seven and is **retracted as an estimate**. Appendix C.12 predicted closed-loop bias; with loop gain ≈ 1 the effect is total. 
**What would work:** pass-through (rate loop off, command straight to the mixer), an open-loop sweep, or the motor-only step the bench guard already supports. None of those is a hand tilt. |
| `FS_THR_ENABLE = 0` to allow arming (2026-12-08)        | Ch 9, c27       | **Open — removes the throttle failsafe.** The aircraft arms and must not fly until a receiver with a distinct failsafe value, or SBUS, is fitted |
| `FS_THR_VALUE` has no valid value on this radio        | Ch 9            | **Open — transmitter fault.** Stick min 999, failsafe output 1000: a threshold must be <989 to be accepted and >1000 to work. Errata c26. Needs the transmitter's failsafe set below its stick minimum |
| No controller is loaded on the aircraft                | Ch 29           | **Partly addressed 2026-12-08.** `UserCodeShadow.cpp` runs the corrected MRAC law at 400 Hz in shadow mode and reports u/e/theta_x/theta_r at 1 Hz; verified by `code/pixhawk_mrac_signature.py`, which requires the step counter to advance. The Pixhawk still does not *fly* the law: no actuator path, and arming is blocked by the safety switch (§5). |
| Stage 3 verified on the aircraft (2026-12-04)           | Ch 29 §1        | **Done** — guard driven ACTIVE→FAILSAFE→ACTIVE: authority exactly 0 in failsafe, recovers by ramping from 0.0019 to 0.05 |
| Pico transmit path built, not enabled                  | Ch 29 §1        | **Open by design** — `SET_ATTITUDE_TARGET` sender verified against pymavlink; `MRAC_TRANSMIT_ENABLED 0` and `MRAC_SHADOW_MODE 1`, and the symbol is not linked into either image |

## Evidence

| Item                                                  | Why it is open                                                                      |
| ----------------------------------------------------- | ----------------------------------------------------------------------------------- |
| The Pico's controller never actuated an ESC           | Shadow mode by design. The parity test proves the arithmetic; nothing proves flight |
| The Pico's law on **real** data (replay parity) | **Closed 2026-12-09.** Prepared a 400 Hz window from real `GYR2` (Pixhawk log 00000309, 725.8–735.8 s, peak 5.8 deg/s) and replayed it through the Pico law and the reference in lockstep: **7 checks, 0 failures**, u/theta_x/theta_r/xm all bit-identical. The law genuinely adapted (theta_x 0 → +1.918, theta_r 1.0 → 3.302, u within ±2.02) with nothing railed. With a zero command theta_x stayed at exactly 0, where the reference law drifts -0.0858 over the same 10 s — the ratchet, measured rather than asserted. The 10 s window is committed at `data/replay/replay309.txt.gz` so the test runs in CI instead of skipping. |
| The Pico's law untested against a *live* command | **Open.** The replay proves arithmetic on real motion, not a command path on the aircraft: with no RC7 the live command is still zero. Needs a bound transmitter or the bench-mode build. |
| `replay_prepare.py` read the wrong GYR2 column | **Fixed 2026-12-09.** It assumed `TimeUS, GyrX, GyrY, GyrZ` and read index 1; this firmware logs `QQfff` = `TimeUS, SampleUS, GyrX, GyrY, GyrZ`, so it guarded on a microsecond counter and rejected all 3.8 M samples as out of range — reporting "no GYR2 samples" on a log full of them. It now looks the column up by name. A second bug followed: one corrupt record (`TimeUS` = 1.3e19) poisoned the monotonicity filter and dropped 2.7 M samples; absurd timestamps are now skipped without becoming the reference. Four tests cover both. |
| The Pixhawk panel had never run until 2026-12-03      | Every `userhook` was behind an `#ifdef` whose define was commented out in `APM_Config.h`; the build linked empty functions. Fixed, reflashed, panel verified running |
| Pi Zero never completed an end-to-end `SERIAL2` proof | Needs wiring and a Pixhawk power cycle for `SERIAL2_BAUD=921`                       |
| No aerial-UE characterisation                         | Tool exists (`code/sdr/aerial_ue_bench.py`); needs a live `ppp0`                    |
| No transmit-and-observe capture                       | One radio cannot do both; needs a second, receive-only SDR                          |

## Literature

Three results used in the thesis have no sourced derivation in the collection
that backs it. Each is named in Appendix C, §C.19, rather than paraphrased:

| Gap                             | Text that would close it                  | Why it is absent                        |
| ------------------------------- | ----------------------------------------- | --------------------------------------- |
| The optimal estimator in full   | Simon, _Optimal State Estimation_         | Not in the collection                   |
| Real-time scheduling bound      | Liu, _Real-Time Systems_                  | Not in the collection                   |
| Small-aircraft static stability | Beard & McLain, _Small Unmanned Aircraft_ | A file of that name is a different book |

## Where the Zephyr work lives

The HIL bench firmware --- the MAVLink bridge between the Pixhawk and the
STM32F3, the actuator application, and the LoRa tooling --- was outside
version control until 2026-12-03. It is now at
[hamid-Team/zephyr-drone-apps](https://github.com/hamid-Team/zephyr-drone-apps),
89 files.

That repository states its own gaps: the applications will not build as
cloned because the vendored MAVLink C library is excluded, and no harness in
it flies a vehicle. Its files named `_old` are superseded drafts, kept rather
than deleted, for the same reason the thesis keeps its retracted statements.

## Claims deliberately not made

- **OpenRAN / RIC.** srsRAN 4G has no E2 interface. The project ran an autonomic
  manager, not a near-RT RIC. Appendix C, §C.16–C.17 says so explicitly.
- **HackRF as an eNodeB for a FDD UE.** Half-duplex; demonstrated in practice
  (`data/sdr/README.md`), not merely argued.
- **LTE as a control link.** The measured 34.7 ms round trip cannot carry a
  400 Hz loop; the autonomous manager never routes control over LTE.

## How to close an item

Per `CONTRIBUTING.md`: add the evidence, and if a previous claim was wrong, wrap
it in a `corrected` box with the next number and add it to the errata index.
