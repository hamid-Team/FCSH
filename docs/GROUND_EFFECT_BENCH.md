# Ground effect: a predicted table, a bench procedure, and an acceptance criterion

Status: **predicted, NOT measured.** No proximity measurement has been made on
this airframe. This document states the prediction first, so that the measurement
can _refute_ it rather than be fitted to it after the fact.

## Why this test

Every thrust number in this project comes from open-air tests. Near the ground
that assumption fails, and the failure is **invisible in telemetry** — the flight
controller never reports "ground effect", so the only evidence is a measurement
made on purpose.

The physics is old and simple. Cheeseman and Bennett's result for a rotor near a
surface is a thrust multiplier

    eta(z) = 1 / (1 - (R / 4z)^2)          eta = thrust near surface / open-air thrust

with **R = 0.1016 m** for this aircraft's 8x4 in propeller (thesis, Ch. 4).
`code/proximity_effect.py` implements it; `scripts/check_proximity.py` gates it.

## The prediction, before any measurement

| Height    | z (m)  | eta predicted | extra thrust |
| --------- | ------ | ------------- | ------------ |
| **0.5 R** | 0.0508 | **1.333**     | **+33.3 %**  |
| 1.0 R     | 0.1016 | 1.067         | +6.7 %       |
| 2.0 R     | 0.2032 | 1.016         | +1.6 %       |
| 4.0 R     | 0.4064 | 1.004         | +0.4 %       |

**Two things are expected to be wrong with these numbers, and that is the point:**

1. The model is **first-order**. Published CFD for small rotors reports
   **+20-26 %** near the ground, not +33 %. The 0.5 R value is above what the
   literature measures, which is what a first-order model does near its own
   singularity.
2. It is **not this aircraft**. A 5 in duct, an 8 in propeller and a flat plate
   all give different curves.

So the measurement is designed to answer: **how far from theory is this airframe,
and where does the difference begin?**

## Procedure

**Equipment:** the aircraft on its existing thrust rig; the PDB current sensor or
an inline meter; four rigid boards of increasing height, or one board on a
height-adjustable support; the usual props-off precautions.

**Method:** one motor at one throttle, measured four times, at four heights.

| Step | Action                                                                                                                                     |
| ---- | ------------------------------------------------------------------------------------------------------------------------------------------ |
| 1    | Props OFF. Mount a single motor on the rig, pointing **down**, over a flat board.                                                          |
| 2    | Set the board to **0.5 R** (0.0508 m) below the rotor plane. Measure accurately — this is the value in the denominator.                    |
| 3    | Props ON, aircraft **restrained**, no people within 2 m.                                                                                   |
| 4    | Run **one** throttle setting (e.g. 50 %) for 10 s. Record thrust (or motor current as a proxy, noting it is a proxy) and RPM if available. |
| 5    | Repeat at **1 R, 2 R, 4 R**, and once with no board (open air = the reference).                                                            |
| 6    | Repeat the whole set a second time, to see the run-to-run spread before believing any difference.                                          |

**Do not** vary throttle between heights in the first pass: eta is a ratio, and a
changing throttle confounds it.

## Acceptance criterion, stated before the data

The measured ratio `eta_meas(z) = thrust(z) / thrust(open air)` is compared with
the prediction:

| Height | Accept as "consistent with theory"   | Refute            |
| ------ | ------------------------------------ | ----------------- |
| 1.0 R  | **1.00 - 1.10**                      | outside this band |
| 2.0 R  | **1.00 - 1.03**                      | outside this band |
| 4.0 R  | **0.99 - 1.01**                      | outside this band |
| 0.5 R  | **1.10 - 1.40** (wide, deliberately) | outside           |

The bands are asymmetric on purpose: the model over-predicts near the ground, so
the acceptance band is wider there. **A result outside a band is a finding**, not
a failed test, and is recorded as such.

## What each outcome would mean

| Outcome                                                      | Meaning                                                                                                                                               |
| ------------------------------------------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------- |
| all four inside the bands                                    | the first-order model is adequate for this airframe at these heights; usable as a checked input to any low-altitude work                              |
| 1 R and 2 R inside, 0.5 R high                               | the model fails only near its singularity, as expected — the recorded table is then the measured one, with `0.5 R` marked "model invalid"             |
| anything outside at 2 R or 4 R                               | the model is **not** adequate even far from the singularity, and this airframe differs from theory in a way worth understanding before any low flight |
| the run-to-run spread exceeds the difference between heights | the rig cannot resolve the effect; the test has shown that, which is also a finding                                                                   |

## What is NOT claimed

- **No threshold is changed** on the aircraft by this test.
- **No flight is authorised** by a passing result: the aircraft's blockers are
  elsewhere (RC frozen, no radio failsafe, weak pack).
- The model in `code/proximity_effect.py` is **not** replaced by the data unless
  the data is good — that means the two repeats agree to within the difference
  being claimed.

## Machine-readable bands

The acceptance bands above are duplicated in `code/proximity_effect.py` as
`ACCEPTANCE_BANDS`, so that `scripts/check_proximity.py` fails if the prediction
ever drifts outside the range the document promises. A band written only in prose
drifts the first time someone edits a constant.

## Where this fits

This is the same discipline as `docs/HOVER_TEST_PLAN.md`: state the criterion
first, measure once, and record the outcome whether or not it was the expected
one. It is also the reason `scripts/check_proximity.py` exists — a model that is
used in a test must itself be checked, or the test inherits its errors.
