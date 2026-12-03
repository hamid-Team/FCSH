# Literature map — theory and practice sources for `thesis_unified.tex`

This file is the consolidated record of six rounds of book and paper assessment
(~215 files examined). It is organised **by chapter of the thesis**, not by book,
because the only useful question is _"what does chapter N gain, and from where?"_

Rules this map follows:

- **Fit** is judged against the gap in that chapter, never against the book's
  general merit. A good book that adds nothing is listed under _rejected_.
- **Best use** always names the section, not the whole book.
- **Verdict** says whether it is worth writing, and whether it costs a new
  bibliography entry or only a new `\cite`. Quotes are short and attributed;
  no book text is reproduced.
- Every page/section reference was read in the supplied PDF, unless marked
  _not verified_.

Status legend: **[IN]** inserted and building · **[PART]** partly inserted · **[PLAN]** agreed, not written ·
**[REPAIR]** correctness fix, not an addition · **[SKIP]** assessed, rejected ·
**[BLOCKED]** wanted, source not in the collection.

---

## 1. Where the thesis stands

| Item             | Value                                                                                  |
| ---------------- | -------------------------------------------------------------------------------------- |
| Pages / words    | 322 / ~116,000                                                                         |
| Chapters / parts | 41 / 8 parts                                                                           |
| Bibliography     | **32 entries, all cited** (10 → 9 after `9c8ae87`; 27 before Appendix C; 32 after)     |
| Are all cited?   | 3 were never cited (`ai2024`, `joseph2018ros`, `lee2015mavlink`); `cyb2024` was unsafe |
| Retraction boxes | 24 (c1–c24), indexed in Appendix E; Appendix D is the repository appendix              |

**The three real gaps**, which no file in the collection closes:

1. **Estimation.** The EKF is described in four equations and never compared to
   published practice or validated at this scale.
2. **Real-time scheduling.** "The loop period caps the bandwidth" is asserted,
   not derived from scheduling theory.
3. **Published validation on a small multirotor.** The thesis's honest statement
   is that the Pico loop was never connected to an ESC; no comparable published
   result is placed beside it.

The remaining ~90% of the collection is build guides, surveys, fixed-wing texts
and adjacent domains. That is the normal shape of a downloaded folder, and it is
why the marginal value of another batch is near zero.

---

## 2. Do not use — and why

| Source                                                                                                                                                                                          | Reason                                                                                                                                                                                                                                        |
| ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **`cyb2024`, Cybellium, _Mastering Drone Design and Programming_**                                                                                                                              | Self-published, no ISBN, no named author, no publisher address. Front matter carries only a copyright line. Generic summaries. Was cited in `ch_theory_03_stack.tex`. **Removed** (`9c8ae87`); replaced by Shmaliy & Zhao for the same claim. |
| _**MAVLink for Dummies**_                                                                                                                                                                       | States the v1 header (`0xFE`, 17-byte packet). The thesis uses MAVLink v2 (`0xFD`). Citing it would contradict the thesis's own correct statement.                                                                                            |
| **PIXHAWK 2.1 assembly guide (Hex.aero)**                                                                                                                                                       | Reseller sheet for a different board (2.1 "Cube" vs 2.4.8). Not a datasheet.                                                                                                                                                                  |
| _**Autonomous Drones with Cognitive Deep Learning**_ (Apress)                                                                                                                                   | Subtitle is "Build AI-Enabled **Land** Drones". It is a rover book.                                                                                                                                                                           |
| **Stoppa, "Building a Drone from Scratch" (ELC 2016)**                                                                                                                                          | He explicitly builds a **4WD ground vehicle**.                                                                                                                                                                                                |
| **Russon, _How to Build a Quadcopter Drone_**                                                                                                                                                   | Self-published hobbyist ebook — the same weakness just removed from the bibliography.                                                                                                                                                         |
| **Prociuk** (`.djvu`)                                                                                                                                                                           | Scanned, OCR garbled; cannot quote accurately.                                                                                                                                                                                                |
| **Radar ×2, _Information-Theoretic Radar_**                                                                                                                                                     | Different domain. Radar appears in the thesis only as an LTE spectrum note.                                                                                                                                                                   |
| _**Navigation and Control of Autonomous Marine Vehicles**_                                                                                                                                      | Hydrodynamics, not rotors.                                                                                                                                                                                                                    |
| **Zou et al., _Hybrid Propulsion_**; fixed-wing hybrid report                                                                                                                                   | Powertrain domain not in this build.                                                                                                                                                                                                          |
| **Bestaoui Sebbane, _Multi-UAV Planning_**; IEEE TAES _Multi-UAV Task Assignment_; Tsourdos, _Cooperative Path Planning_; Yanmaz (for fleets)                                                   | One vehicle. No fleet, no task allocation.                                                                                                                                                                                                    |
| **Ollero & Siciliano, _Aerial Robotic Manipulation_**                                                                                                                                           | Arms on drones.                                                                                                                                                                                                                               |
| **Schmidt et al., flutter controllers for a flying-wing; _Structural analysis of fixed-wing_; Barnard (as primary); Lennon, _RC Model Aircraft Design_; Sóbester (×2)**                         | Fixed-wing or model-aircraft aerodynamics.                                                                                                                                                                                                    |
| **Kitagawa, _Flapping Wing of the Drone Beetle_**                                                                                                                                               | Insect kinematics.                                                                                                                                                                                                                            |
| **MATLAB UAV Toolbox R2022b**                                                                                                                                                                   | No MATLAB in this build.                                                                                                                                                                                                                      |
| **ESP8266/ESP32/Max10 SDR; Elektor ×2**                                                                                                                                                         | The thesis states plainly that there is no ESP32 in the build.                                                                                                                                                                                |
| **Instructables (Navio2, "Autonomous Drone Using RPi"), _Building a Quadcopter with Arduino_, DIY Drones guides**                                                                               | Parts-list tutorials, no citable claim.                                                                                                                                                                                                       |
| **AI & ML Powering Agents of Automation; GeoAI and Human Geography; insect flight mill**                                                                                                        | Business, geography, entomology.                                                                                                                                                                                                              |
| **Duplicates** — 92-slide protocol deck; UAV'08 symposium; IGI _Breakthroughs_; Nova _UAV Fundamentals_; Gonzalez Vol. 2; Pradel ×2; Valavanis ×2; Bestaoui ×2; Baichtal ×2; Towaha ×2; Korn ×2 | Already counted once.                                                                                                                                                                                                                         |
| **`ProjectReportFinal.pdf`**                                                                                                                                                                    | **Not** the project report. A zero-citation ResearchGate preprint (Deeksha Rao, fixed-wing). Must never be cited as a source of this project's results.                                                                                       |

---

## 3. By part — what each chapter gains

### Part I — Foundations (Ch. 1–3)

| Chapter | Addition                                                                                                           | Source (section)                                           | Status |
| ------- | ------------------------------------------------------------------------------------------------------------------ | ---------------------------------------------------------- | ------ |
| 1       | Why a small aircraft is **rate-hungry**: angular acceleration scales as $1/d$ at fixed tip speed                   | Mahony, Kumar & Corke, IEEE RAM 2012, §Scaling             | [IN] §1.4 `sec:theory-scaling` |
| 1       | Aerofoil level: lift curve, profile drag, momentum theory of a rotor                                               | Küchemann, _The Aerodynamic Design of Aircraft_ (1978), §3 | [PLAN] Küchemann |
| 1       | Rotor figure of merit — what the 0.7–0.8 typical band means                                                        | Leishman / Quan §2 (already owned)                         | [SKIP] already covered §1.3.2 |
| 2       | MAVLink as a **deliberate tier boundary**, chosen with the architecture, not found later (`\SI{8}{byte}` overhead) | Meier et al., PIXHAWK, ICRA 2011                           | [IN] §2.2.1 |
| 2       | Field overview, replacing weaker surveys                                                                           | Valavanis (ed.), _Advances in UAVs_                        | [SKIP] optional |
| 3       | **FIR vs IIR state estimators** — a planted step is forgotten by an FIR window                                     | **Shmaliy & Zhao, ch. 6–8**                                | [IN]   |

**Note on the Shmaliy insertion.** `ch_theory_03_stack.tex` previously cited
`cyb2024` for "the same structure at a tutorial level." It now cites
`shmaliy2022estimation` for a sharper claim: an optimality claim is only as good
as its assumptions about the process model and the noise. This is the entry's
first use and it is a **repaired** citation, not padding.

---

### Part II — The airframe (Ch. 4–7)

| Chapter | Addition                                                                                                                | Source (section)                                                           | Status |
| ------- | ----------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------- | ------ |
| 4       | Endurance = energy density × propulsive efficiency × mass fraction; the battery mass fraction is the binding constraint | Fahlstrom & Gleason, _Introduction to UAV Systems_, 4e, ch. 4              | [IN] §4.8.6 + `tab:enduranceledger` |
| 4       | Flat-voltage model is optimistic: internal resistance rises with discharge, usable capacity falls at high C-rate        | Yang, _Advanced Battery Management System_, ch. on SOC/internal resistance | [IN] §4.8.6 |
| 4/5     | **Static thrust by momentum theory** — a prediction that can be bench-checked                                           | McCormick, _Flight Testing and Applied Aerodynamics_, §3.9                 | [IN] §4.8.7 `sec:staticthrust` |
| 4/5     | The bench measurement that checks it                                                                                    | Norris, teeter-totter thrust rig                                           | [SKIP] not done — see §4.8.7 |
| 5       | Motor constants, $K_v$, winding resistance                                                                              | Currey, _Aircraft Landing Gear…_ (for mass) / vendor winding physics       | [PLAN] |
| 7       | Indoor altitude accuracy **measured** on a comparable platform, then programmed                                         | Oskooei, MSc thesis, Politecnico di Milano 2020                            | [PLAN] |

---

### Part III — Avionics and software (Ch. 8–14)

| Chapter | Addition                                                                                                                                                 | Source (section)                                                                                | Status |
| ------- | -------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------- | ------ |
| 9       | "The indicator lies, the parameter is the truth" — a practitioner statement of the parameter-audit method                                                | Audronis, _Designing Purpose-Built Drones for ArduPilot Pixhawk 2.1_, ch. on the parameter tree | [IN] §9.1.1 |
| 15 | **Rotor drag and blade flapping** — a horizontal force in the underactuated directions that high gain cannot dominate. The thesis model has no such term | Mahony, §Blade Flapping and Induced Drag                                                        | [IN] §15.5 `sec:rotordrag` |
| 10      | Underactuation is a **design choice**: the XSF gains two inputs by tilting two rotors                                                                    | Pradel et al., MAV07 2007                                                                       | [IN] §15.3 `alloc` |
| 15 | The 4×4 mixer as a special case of general control allocation                                                                                            | Dekoulis, _Generalized Control Allocation Scheme for Multirotor UAVs_                           | [IN] §15.3 |
| 15 | Flapping is real and has been **estimated at 0.38° / 0.25° RMSE by Kalman filter** — the size of the omitted term                                        | Derbel (ed.) 2019, ch. 16 (already owned)                                                       | [IN] §15.5 |
| 10      | EKF vs **nonlinear complementary observer**: one states its uncertainty, the other converges deterministically for a few hundred cycles                  | Mahony, §Attitude Estimation                                                                    | [PLAN] |
| 14      | MCU clock, **5 UARTs** (one high-power), 2× CAN, **STM32F103 failsafe co-processor**, documented LED/arming states                                       | Geeetech PIXHAWK manual 2015 — **reseller manual, Pixhawk 1; flag provenance**                  | [IN] §14.4.1 |
| 14      | Crystal selection and load-capacitance                                                                                                                   | ST AN2867 (already assessed, batch 2)                                                           | [SKIP] not cited |

---

### Part IV — The Pico flight controller (Ch. 15–21)

| Chapter | Addition                                                                                                                | Source (section)                                                                                  | Status |
| ------- | ----------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------- | ------ |
| 15      | Quaternion propagation and the 4×4 mixer in state-space form                                                            | Stevens & Lewis, _Aircraft Control and Simulation_ 3e, §8.6                                       | [PLAN] Stevens §8.6 |
| 15      | Linearisation procedure → hover eigenvalues                                                                             | Stevens §8.6; method cited from Esfandiari §4.6 **or** Yang & Abramova _(pick one)_               | [PLAN] |
| 14 | `SERIAL2 = uartD = TELEM 2` cross-check against a five-UART datasheet                                                   | Geeetech manual                                                                                   | [IN] §14.4.1 |
| 17      | **`SERIAL2_BAUD = 921` is the published value** — and the same published instructions then connect at 57600             | Al-Kadhim, _Communicating with Raspberry Pi via MAVLink_ (SSRN 3318130)                           | [IN] §17.9 |
| 17/22   | **At-most-once, non-idempotent actuation** — the formal name for "the command that returned was not the one that fired" | Koutsoubelias & Lalis, _Programming and Testing Support for Drone Based Applications_, PhD thesis | [IN] §17.6.1; §22.3.1 |
| 19      | The ROS 2 / MAVROS / Gazebo stack is a published curriculum; the failure to get frames through was project-specific     | Cañas et al., _Electronics_ 2020                                                                  | [IN] §19.1.1 |
| 21      | **SIL/HIL ladder exists as a product** — this thesis walked it by hand                                                  | Dai et al., _RflySim_, ICUAS 2021                                                                 | [IN] §23.3.1 |
| 21      | HIL with **no network in the loop**                                                                                     | Cho et al., IEEE Access 2022 _(optional)_                                                         | [SKIP] optional |

---

### Part V — Custom control (Ch. 22–25)

This is where the two strongest results live and where the gap is most visible.

| Chapter | Addition                                                                                                                                                                                                                                 | Source (section)                                                                 | Status                                    |
| ------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------- | ----------------------------------------- |
| 22      | Discrete stability and the loop-period/bandwidth relation, derived rather than asserted                                                                                                                                                  | Bianchi, _Adaptive Filtering…_; ST AN2867 sampling notes                         | [IN] §22.2 |
| 22/25   | **Persistent, non-vanishing disturbance → integral windup.** The reference law belongs to the class for which an **extended-state observer / sliding-mode term** is required; without one the integrator absorbs the error without bound | **Zhang, Quan & Cai, IET CTA 2011, doi 10.1049/iet-cta.2010.0273**               | [IN] §25.6.4 `sec:persistent-disturbance` |
| 22/25   | Standard quadrotor PID structure, sourced instead of derived                                                                                                                                                                             | Quan §12.3.1 (already owned)                                                     | [IN] §24.2.1 |
| 24      | Rate loop: phase margin is the binding constraint; gain varies with throttle and pack voltage                                                                                                                                            | Quan §12.3.1; Stevens §9                                                         | [PART] §24.3 (phase margin stated; gain scheduling left open) |
| 25      | **Replay harness = system identification** experiment                                                                                                                                                                                    | Quan §12.2 (already owned)                                                       | [IN] §25.3 `sec:whatkind` |
| 25      | MRAC replay, rail time, sigma sweep framed as a **flight-test technique**, not a simulation                                                                                                                                              | Stevens §9; Tischler ch. 21 in Marqués                                           | [IN] §25.3.1 |
| 25      | What a flight test is versus a replay: test cards, instrumentation, data reduction                                                                                                                                                       | Corda, _Intro to Aerospace Engineering with a Flight Test Perspective_ 2e, ch. 2 | [IN] §25.3.1 |
| 25      | Someone else **flew** a modern controller on an AR.Drone-class airframe                                                                                                                                                                  | Michel et al., tube-based MPC for AR.Drone 2.0                                   | [IN] §25.10 |
| 29      | **Fail-safe on controller loss**: a node executes pending calls to completion, then enters fail-safe                                                                                                                                     | Koutsoubelias                                                                    | [IN] §29.4 note |

---

### Part VI — The link (Ch. 27–28)

| Chapter | Addition                                                                                                   | Source (section)                        | Status |
| ------- | ---------------------------------------------------------------------------------------------------------- | --------------------------------------- | ------ |
| 27      | Telemetry is a loss-tolerant, latency-bounded channel by design — a lost frame is normal, not exceptional  | Yanmaz, _Drone Networks_ (Habilitation) | [IN] §27.2.1 |
| 27/34   | Air-to-ground path loss is **altitude-dependent**; an indoor bench result cannot be extrapolated to flight | Vinogradov et al., arXiv:1901.02306     | [BLOCKED] source not in collection |

---

### Part VII — Hardware and manufacture (Ch. 30–36)

| Chapter      | Addition                                                                                                                                              | Source (section)                                                                     | Status |
| ------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------ | ------ |
| 23/31        | Industry bring-up checklist with a **pass criterion per step** (short-circuit → power → sequencing/reset → board test), versus this build's procedure | Singh et al., _Industrial System Engineering for Drones_, ch. 5                      | [IN] §30.2.1 |
| 30/41        | **The certification gate this thesis stops short of**: safety, emissions, immunity, drop/shock/vibration                                              | Singh ch. 7; Pratt, _Flight Control Systems_ (industrial redundancy/DO-178 concerns) | [IN] §30.2.1 |
| 31/36        | Designing an RP2040 board — method, not content                                                                                                       | Hinchliffe & Everard, _Design an RP2040 board with KiCad_                            | [SKIP] method only — not used |
| 2 (diagrams) | Power tree (battery → PDB → BEC → 5 V rails) is a textbook **systems-integration** object                                                             | Moir & Seabridge, _Aircraft Systems_ 3e                                              | [PLAN] |

---

### Part VIII — Evaluation and conclusions (Ch. 37–41)

| Chapter | Addition                                                                          | Source (section)                                                                      | Status |
| ------- | --------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------- | ------ |
| 40      | The survey both comparison chapters should have had                               | Ebeid et al., _Survey of Open-Source UAV Flight Controllers and Flight Simulators_    | [IN] §41.4.1 |
| 41      | Product claims are engineering claims; the regulatory gate is not solved anywhere | Bartsch & Coyne, _Aviation Law and Drones_ _(optional)_                               | [SKIP] optional — not used |
| 26      | Published decomposition of a complete flight controller, laid against Ch. 26      | Cheng, West & Einstein, _End-to-end Analysis and Design of a Drone Flight Controller_ | [IN] §26.1 |

---

## 4. Wanted, but not in the collection — the three real gaps

| Gap                                      | Book                                                           | Why it closes the gap                                                                                                                              | Why nothing uploaded substitutes                                                                                                                                                             |
| ---------------------------------------- | -------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Estimation**                           | **Simon, _Optimal State Estimation_ (Wiley 2006)**             | The standard derivation of the KF/EKF with the assumptions made explicit; the thesis's four-equation section would gain its conditions of validity | Shmaliy & Zhao (now cited) is the FIR/Kalman robust-optimal companion and is **already better than what the thesis had** — but it does not replace Simon for the conventional EKF derivation |
| **Real-time scheduling**                 | **Liu, _Real-Time Systems_ (Prentice Hall 2000)**              | Derives why a loop period bounds achievable bandwidth — the thesis asserts this                                                                    | Nothing uploaded addresses scheduling                                                                                                                                                        |
| **Small-aircraft dynamics and autonomy** | **Beard & McLain, _Small Unmanned Aircraft_ (Princeton 2012)** | The canonical small-UAV dynamics, autopilot and estimation text; direct comparison for Ch. 15/22                                                   | Stevens is a full-size aircraft text; Fahlstrom is systems-level; nothing else is close                                                                                                      |

_Note on file name:_ a PDF named `Small_Unmanned_Aircraft_-_Randal_W_Beard.pdf`
was supplied, but its table of contents is a **fixed-wing design-process book**
(chapters on wings, fuselages, undercarriages, "The Process of Design"). It is
**not** Beard & McLain. It is cited above as nothing; Beard & McLain is still
absent.

---

## 5. Where the proposed work is bounded

|                                           |                                                                |
| ----------------------------------------- | -------------------------------------------------------------- |
| New bibliography entries                  | ~18 (taking the file from 9 to ~27)                            |
| New `\cite` calls to **existing** entries | 6 — Quan §12.2/§12.3.1, Derbel ch. 16, plus the Shmaliy repair |
| Insertions                                | ~30, all inside existing chapters                              |
| Words                                     | ~6,000                                                         |
| New chapters                              | none                                                           |
| Renumbering                               | none                                                           |

---

## 6. Open work in the thesis itself (not literature)

These are measured defects, independent of the reading list:

| Defect                                                                                                     | Location                                |
| ---------------------------------------------------------------------------------------------------------- | --------------------------------------- |
| ~~Motor photo caption serves as the credit~~ — credit is `\crmotor` from credits.json, name matches the file (2026-11-30) | `ch_unified_02_propulsion.tex` line 29 |
| ~~Every photo credit ends with a double period~~ — fixed in `make_plate_credits.py`, regenerated (2026-11-30) | all `\hardwarephoto` call sites  |
| ~~Stale self-description "33 chapters / 193 pages"~~ — rewritten as 41 chapters / 4 appendices (2026-11-29) | `thesis_unified.tex` ~line 2538          |
| ~~~15 stale hard-coded `Ch. N` references in the D1–D10 table~~ — all ten now use `\ref`; six were wrong (2026-11-30) | `thesis_unified.tex` ~line 2441 |
| ~~HIL ladder MIL/SIL/PIL/HIL labels hard-coded~~ — now `\ref` (2026-11-30)                                 | `ch_unified_23_hil.tex`                 |
| ~~`ai2024`, `joseph2018ros`, `lee2015mavlink` never cited~~ — deleted (2026-11-29)                         | `refs.bib`                              |
| ~~GP4/GP5 mislabelled as ESC 3/4~~ — pin table already carries a `corrected` box; `pin_assignment.png` already routes ESCs to GP2/3/14/15 as `motor_mixing.py` does. The untracked `pcb_layout_*.puml` sketches still show the old routing but are not included in the build (2026-11-30) | `tab:hw:pico:pins`, `pcb_layout_*.puml` |
| ~~`ARMING_CHECK=0`~~ — already condemned in a `finding` box (`ch_unified_07_params.tex` line 72). Still open: `\texttt{BATT\_MONITOR=0}`, failed internal compass, `FS_THR_VALUE` 975→1050 (c5 box covers it), no `BATT_FS_LOW_ACT` | flight-safety chapter |

---

## Appendix C — six new sources, one new section per topic

`app:background` (Appendix C, `sources/ch_app_background.tex`) supplies the
derivations the theory chapters use without stating. Nine sources are cited; five
are new to `refs.bib`, and every one was verified before entry:

| Key | Source | Topic | In the collection? |
|---|---|---|---|
| `kephart2003autonomic` | Kephart \& Chess, *The Vision of Autonomic Computing*, Computer 36(1), 41–50, 2003 | MAPE-K split (§C.6) | **No** — DOI verified |
| `ieee647_2006` | IEEE Std 647-2006, *Single-Axis Laser Gyros* | Allan variance, ARW (§C.4) | **No** — verified; §12.11 is the ARW test |
| `ieee952_2020` | IEEE Std 952-2020, *Single-Axis Interferometric Fiber Optic Gyros* | same terminology (§C.4) | **No** — DOI verified |
| `maybeck1979` | Maybeck, *Stochastic Models, Estimation, and Control*, Vol. 1, Academic Press 1979 | KF as Bayes' rule (§C.5) | **No** — standard text, cited by chapter only |
| `batteryuniversity2019` | Battery University, BU-902/BU-802a/BU-410 | cell resistance and temperature (§C.7) | **No** — web edition |

Already in the collection and reused: `mahony2012multirotor` (LQR behind the
scaling claim, §C.1), `quan2017` and `corda2022flighttest` (rotor in edgewise
flight, §C.3), `yang2019bms` (equivalent-circuit model, §C.7).

**C.9–C.13 add no sources and cite none.** They are firmware evidence, in the
same category as Appendix B: every claim about a method is checked against the
3.6.12 tree. `AC_PID::get_i` is clamping anti-windup with a fixed `I_MAX` clip;
`AC_PID::set_input_filter_d` is a backward-difference derivative followed by a
first-order filter; `AP_MotorsMatrix` scales all roll/pitch demand by
`rpy_scale` rather than clipping axes independently. [SKIP] for every book in
the collection -- none of them describes this firmware. The discretisation,
identification and frame sections are derivations (Euler/Tustin, least
squares, NED/FRD), not paraphrases, so they cite nothing either.

**C.14–C.16 are the radio layer.** Three sections added 2026-12-01, none
citable to literature in the collection:

- `sec:app:sdr` (sampling, I/Q, quantisation) and `sec:app:duplex` (FDD vs TDD)
  are derivations, citing nothing, and anchored to `tab:hw:lte:sdr` and the
  `enb.conf` of Appendix E.
- `sec:app:oran` cites `openran2026project`, which is **the project's own
  documentation**, not a published source. It is cited as evidence of a plan,
  not as literature: that document lists "OpenRAN integration: Implement
  flexRIC xAPP for dynamic link switching" under *Remaining Work (10%)*.
  OpenRAN was never built and appears nowhere else in the thesis.
- `OpenRAN_v2.pdf` and `OpenRAN_v3.pdf` in `~/resources` are both this same
  internal document; neither is a literature source.

Two findings recorded in C.14/C.15 that the thesis previously only asserted:
(i) the cell was 5 MHz, not 20 — `enb.conf` sets no `n_prb`, so srsRAN's
default of 25 PRB applies, and the table's "20 MHz" is the HackRF's maximum
sample rate, not a channel; (ii) the configured pair EARFCN 1200/19500 is
1805/1740 MHz, a 65 MHz separation, i.e. **FDD**, which a single half-duplex
HackRF cannot serve. Both are now derived rather than stated.

**C.17 and the two AERPAW papers.** `sec:app:path` sets out what the SDR and
OpenRAN paths would take and what each would earn, and cites the only
peer-reviewed evidence of a drone flying on an open-source cellular network:

| Key | Source | Why it is cited |
|---|---|---|
| `aerpaw2022works` | Abdalla, Yingst, Powell, Gelonch-Bosch \& Marojevic, *Open-Source Software Radio Platform for Research on Cellular Networked UAVs -- It Works!*, IEEE Commun. Mag. 60(2):60--66, 2022, DOI 10.1109/MCOM.001.2100394 | Precedent for airborne LTE/5G goodput and latency measurement |
| `aerpaw2024oran` | Moore, Abdalla, Ueltschey \& Marojevic, *Next Generation Cellular Networks Prototyping O-RAN Enabled UAV Experimentation for the AERPAW Testbed*, IEEE Commun. Mag. 63(2):78--84, 2025, DOI 10.1109/MCOM.001.2400327 | The one case of a flying UAV against a real FlexRIC near-RT RIC and E2 KPM xApp |

Both DOIs were verified against IEEE/NSF records rather than inferred; the
first two DOIs written for these entries were wrong and were corrected before
commit. Neither paper is in the collection -- they are cited as published work
that defines what the claim would have to meet, not as sources this project
read in full.

**Stage 1--3 scripts** live in `~/srsran_lab/` (`gnu-radio/band3_sweep.py`,
`gnu-radio/band3_spectrum.py`, `aerial_ue_bench.py`, `link_manager.py`,
`links.yaml`, `README_STAGE123.md`). They are tooling, not literature, and add
no bib entries. All four print SKIP rather than a fabricated number when their
target is absent, verified on 2026-12-02.

**Skogestad & Postlethwaite** was the obvious sensitivity-function source and is
**not in the collection**. §C.2 therefore derives $S$ and $T$, the $S+T=1$
identity and the $f_{45}\approx 1/12h$ sampling bound from the definition of
the loop, and cites nothing — rather than cite a book this project has not read.
The same applies to Simon (EKF derivation) and Liu (scheduling): §C.8 names both
as absent and does not paraphrase them.

**McCormick**: the collection has `mccormick2011flighttest` only, which is the
*flight-test* book, not *Aerodynamics, Aeronautics and Flight Mechanics*. §C.3
uses Corda and Quan instead, both of which carry the rotor power and
momentum material.

---

## Appendix B — no new sources

`app:pipeline` (Appendix B, `sources/ch_app_pipeline.tex`) is evidence from the
firmware itself, not from the literature: every constant is quoted from the
ArduCopter 3.6.12 tree in `~/references/ardupilot-3.6`. It adds no bib entries
and cites none. [SKIP] for every book in the collection — the ones that cover
this ground (Simon for the estimator internals, Quan for the loop) are already
[IN], and neither describes ArduPilot's own tables.

The errata and LTE appendices became D and E automatically when Appendix C was
inserted before them: every reference is a `\ref`, so no letter is hard-coded in
prose.

---

_Maintained alongside `thesis/sources/thesis_unified.tex`. Build state at time of
writing: 322 pages, `latexmk` rc=0, 0 errors, 0 overfull, 0 missing characters,
0 undefined references (21 silent lmodern font-shape substitutions, reported
separately), 24 retraction boxes (c1–c24). Appendix B is 9 pages; Appendix C is
21 pages (including the notation table, claim index, the three radio-layer
sections and C.17); Appendix D is the repository appendix; Errata is E and
LTE is F. 35 bib entries, all cited._
