# Plant identification: measuring k and tau on the airframe

**Status: procedure written and tool tested; no flight data yet.**

Chapter 29 §2 says the airframe model "has not been measured on this
airframe", and §3 argues the reference model (`A_m = 166.6 rad/s`, a 6 ms time
constant) is faster than the aircraft. This is how to settle both, using the
tool in `code/identify_plant.py` and a log from the Pixhawk.

Everything below happens **before** the Pico is given any authority. The point
is to replace a guess with a measurement, not to fly the adaptive law.

---

## The method

From Appendix C, §C.12. The roll-rate plant is modelled as first order:

```
ω(s) / δ(s) = k / (τs + 1)
```

Discretised by backward Euler it becomes

```
ω[k] = a·ω[k-1] + b·δ[k-1]
a = τ/(τ+T),   b = kT/(τ+T)
```

and least squares over the samples recovers `a` and `b`, giving `τ = aT/(1-a)`
and `k = b/(1-a)`.

---

## Stage A — fly one definite step

|          |                                                                     |
| -------- | ------------------------------------------------------------------- |
| Aircraft | Props **on**, on the bench or in the clear, **no Pico in the loop** |
| Mode     | STABILIZE or ALT_HOLD, **not** GUIDED                               |
| Control  | the Pixhawk's own rate loop, unchanged                              |
| Input    | a single sharp roll stick step, held 1–2 s, then released           |
| Log      | `LOG_BITMASK` including `RATE` and `GYR2`                           |

Why a stick step and not a Pico-driven one: the tool fits command → rate. A
step flown by the autopilot under its own loop is the simplest input that
still exercises the plant, and it needs nothing new on the aircraft.

**Fly more than one.** Left and right, two amplitudes (say 30 % and 60 % of
stick), and record which log is which. A plant that fits differently at two
amplitudes is not first order, and that matters more than the number.

---

## Stage B — pull the log

```bash
# from the Pixhawk over USB
python3 -m pymavlink.tools.mavlogdump --types RATE,GYR2 log.bin > /tmp/rate.txt
```

or copy the `.BIN` off the SD card. The tool reads DataFlash directly, so the
file is enough.

---

## Stage C — fit

```bash
cd ~/drone_repos_final
python3 code/identify_plant.py log.bin
```

Output on a log with a real step:

```
input source: RATE.R (rate setpoint)
GYR2 samples: 24000, input samples: 24000
auto window: 12.3s .. 14.1s (1.80s)

  a = 0.941176   b = 4.705898e-02
  tau   = 40.0 ms
  gain  = 0.8000 (rad/s per rad/s of command)
  fit   = 1998 samples, NRMSE 0.0 %
```

If the automatic window picks the wrong thing, give it one:

```bash
python3 code/identify_plant.py log.bin --start 12.3 --end 14.1
```

A step smaller than `--threshold` (default 0.2 rad/s) will not be found.

---

### A hand tilt cannot identify this plant (2026-12-11)

Measured on the aircraft. The gyro tracked the stick to a correlation of
**+0.991** with matching spread (0.119 vs 0.125 rad/s). Seven windows over the
same log all fitted well (NRMSE 1.6--4.4 %) and returned

| window | tau | gain |
| --- | --- | --- |
| 8.8 s | -24857 ms | 15.3 |
| 7.4 s | -356 ms | 1.20 |
| 7.9 s | 411 ms | 1.10 |
| 11.9 s | 416 ms | 1.05 |
| 23.9 s | 230 ms | 1.05 |
| 10.4 s | 116 ms | 1.10 |
| 19.2 s | 953 ms | 1.02 |

**Every fit is good and every answer is different.** That is not imprecision; it
is the rate loop making the measured rate equal the command, so the plant is
inside the loop and invisible from outside. Appendix C.12 predicted a closed-loop
*bias*; with loop gain near 1 the effect is **total**.

A hand tilt with the rate loop closed therefore cannot identify the plant. Use
pass-through (loop off), an open-loop sweep, or the motor-only step of the bench
guard. A single fit from a closed-loop tilt -- the 43 ms this document once
quoted -- is one arbitrary answer among many and should not be quoted.

## Stage D — judge the fit, do not just read the numbers

| Observation                               | Meaning                                                                                                  |
| ----------------------------------------- | -------------------------------------------------------------------------------------------------------- |
| **NRMSE < 15 %**                          | first-order is a reasonable model at this amplitude                                                      |
| **NRMSE 15–35 %**                         | usable as a bound, not an estimate; check for a second time constant                                     |
| **NRMSE > 35 %**                          | the tool prints INCONCLUSIVE and exits 2. Do not use the numbers                                         |
| `tau` < 10 ms                             | suspect; compare with the 6 ms reference and ask whether the loop is fast enough to see the plant at all |
| `tau` differs > 2× between left and right | the plant is not symmetric; a single `k, tau` is not enough                                              |

### The bias to look for

Appendix C §C.12 is explicit: **a closed-loop step is biased**, because the
estimator's corrections sit between the command and the measurement. A stick
step is closed loop by definition.

Two ways to check whether the bias matters:

1. **Two amplitudes.** If `k` and `tau` agree within 15 % at 30 % and 60 %
   stick, the bias is small relative to the signal.
2. **Compare with the replay.** `code/replay_prepare.py` already produces a
   400 Hz roll-rate series from a GYR2 log. Fit that series against the same
   command and see whether the two fits agree.

If neither check passes, the honest statement is a bound — "`tau` is between
X and Y ms" — not a number.

---

## Stage E — what changes once you have it

| Firmware constant              | Now                | Becomes                                                        |
| ------------------------------ | ------------------ | -------------------------------------------------------------- |
| `A_m` in the reference model   | 166.6 rad/s (6 ms) | comparable to the measured `tau`, per Ch 29 §3                 |
| `σ` (leak) in the adaptive law | 1.0                | re-tuned against `k`                                           |
| `MAX_AUTHORITY_RAD_S`          | 0.05 rad/s         | unchanged — authority is a policy choice, not a plant property |

`A_m` is the one the thesis already predicts will move. §3: _"A slower
reference — comparable to the propeller/motor lag of 50 ms modelled in
Chapter 15 — would be more realistic and would probably reduce the control
demand further."_ This procedure is how that claim gets tested rather than
left as a prediction.

---

## What this does not give you

- **It does not validate the controller.** It measures the plant the
  controller runs against. A correct `k, tau` fed to an unvalidated law
  produces a well-tuned unvalidated law.
- **It does not cover the whole envelope.** One amplitude, one battery
  voltage, one propeller. `k` varies with thrust; the fit is a snapshot.
- **It does not substitute for Stage 3 of `BENCH.md`.** The guard still has to
  be exercised, and actuation still has to be decided.

## Where this fits the plan

| Step                               | Status                                      |
| ---------------------------------- | ------------------------------------------- |
| 1. Firmware reconciled and flashed | done                                        |
| 2. Arming blockers                 | **open** — needs transmitter and battery    |
| 3. Pi Zero link                    | open                                        |
| **4. Identify the plant**          | **procedure and tool ready; needs Stage A** |
| 5. Controller authority            | scaffolding built, not enabled              |

Stage A needs the aircraft flying on the Pixhawk alone — which needs Step 2
first.
